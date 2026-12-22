import csv
from collections import defaultdict

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Count, Prefetch, Q
from django.http import FileResponse, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET, require_POST

from accounts.permissions import is_rh, rh_only, rh_or_admin
from audit.models import AuditLog, changed_fields, log_action, log_read

from .forms import (
    ContractForm,
    DepartmentForm,
    DocumentForm,
    EmployeeForm,
    EmployeeSelfForm,
)
from .models import Contract, ContractType, Department, Document, Employee
from .permissions import can_view_documents, can_view_employee

SORT_FIELDS = {
    "name": "last_name",
    "matricule": "matricule",
    "department": "department__name",
    "hire_date": "hire_date",
    "salary": "base_salary",
}


# --------------------------------------------------------------------------- #
# Employés
# --------------------------------------------------------------------------- #
def _filtered_employees(request):
    """Recherche, filtres multicritères et tri (EF-EMP-04), partagés par la liste et l'export."""
    employees = (
        Employee.objects.select_related("department", "manager", "user")
        .exclude(Q(user__role="ADMIN") | Q(user__is_superuser=True))
    )
    q = request.GET.get("q", "").strip()
    department = request.GET.get("department", "")
    contract_type = request.GET.get("contract_type", "")
    status = request.GET.get("status", "actif")  # par défaut : employés actifs
    sort = request.GET.get("sort", "name")

    if q:
        employees = employees.filter(
            Q(first_name__icontains=q)
            | Q(last_name__icontains=q)
            | Q(matricule__icontains=q)
            | Q(email__icontains=q)
            | Q(job_title__icontains=q)
        )
    if department.isdigit():
        employees = employees.filter(department_id=department)
    if contract_type in ContractType.values:
        employees = employees.filter(contract_type=contract_type)
    if status == "actif":
        employees = employees.filter(is_active=True)
    elif status == "inactif":
        employees = employees.filter(is_active=False)

    field = SORT_FIELDS.get(sort.lstrip("-"), "last_name")
    employees = employees.order_by(f"-{field}" if sort.startswith("-") else field, "pk")
    filters = {"q": q, "department": department, "contract_type": contract_type, "status": status, "sort": sort}
    return employees, filters


@rh_only
def employee_list(request):
    employees, filters = _filtered_employees(request)
    page = Paginator(employees, 15).get_page(request.GET.get("page"))
    return render(
        request,
        "organization/employee_list.html",
        {
            "page": page,
            "f": filters,
            "departments": Department.objects.all(),
            "contract_types": ContractType.choices,
            "sorts": [
                ("name", "Nom (A → Z)"),
                ("-name", "Nom (Z → A)"),
                ("matricule", "Matricule"),
                ("department", "Département"),
                ("-hire_date", "Embauche récente"),
                ("hire_date", "Embauche ancienne"),
                ("-salary", "Salaire décroissant"),
            ],
        },
    )


def sync_employee_cv_document(employee, user=None):
    """S'assure qu'un document de type CV existe pour l'employé s'il a postulé avec un CV."""
    if not Document.objects.filter(employee=employee, doc_type=Document.DocType.CV).exists():
        cand = employee.recruitment_candidates.filter(cv_file__isnull=False).exclude(cv_file="").first()
        if cand and cand.cv_file:
            Document.objects.create(
                employee=employee,
                doc_type=Document.DocType.CV,
                title=f"CV - {employee.full_name}",
                file=cand.cv_file,
                uploaded_by=user,
            )


@login_required
def employee_detail(request, pk):
    employee = get_object_or_404(Employee.objects.select_related("department", "manager", "user"), pk=pk)
    if not can_view_employee(request.user, employee):
        raise PermissionDenied
    log_read(request.user, employee, f"Consultation de la fiche : {employee}")
    rh = is_rh(request.user)
    sync_employee_cv_document(employee, request.user)
    can_reset_password = (rh or getattr(request.user, "is_admin_role", False)) and not (
        employee.user and employee.user.is_admin_role
    )
    context = {
        "employee": employee,
        "is_rh": rh,  # salaire, contrats et historique : RH uniquement
        "can_reset_password": can_reset_password,
        "contracts": employee.contracts.all() if rh else [],
        "history": employee.history.select_related("history_user")[:10] if rh else [],
        "documents": employee.documents.all() if can_view_documents(request.user, employee) else None,
        "is_self": request.user.employee_profile == employee,
    }
    return render(request, "organization/employee_detail.html", context)


@rh_or_admin
@require_POST
def employee_reset_password(request, pk):
    """Crée si besoin le compte d'accès de l'employé (ID = matricule) et réinitialise son mot de passe."""
    import secrets
    from django.contrib.auth import get_user_model
    from django.urls import reverse

    User = get_user_model()
    employee = get_object_or_404(Employee.objects.select_related("user"), pk=pk)

    if employee.user and employee.user.is_admin_role:
        messages.error(request, "Le mot de passe de l'administrateur ne peut pas être réinitialisé ici.")
        return redirect("organization:employee_detail", pk=employee.pk)

    target = employee.user
    if target is None:
        base_username = employee.matricule or f"emp-{employee.pk}"
        username = base_username
        suffix = 1
        while User.objects.filter(username__iexact=username).exists():
            username = f"{base_username}-{suffix}"
            suffix += 1
        target = User(
            username=username,
            first_name=employee.first_name,
            last_name=employee.last_name,
            email=employee.email or "",
            role=User.Role.EMPLOYE,
            is_active=employee.is_active,
        )
        target.save()
        employee.user = target
        employee.save(update_fields=["user"])
        log_action(request.user, AuditLog.Action.CREATE, target, f"Compte créé pour {employee} ({target.username})")

    custom_password = request.POST.get("custom_password", "").strip()
    temp_password = custom_password or secrets.token_urlsafe(9)
    target.set_password(temp_password)
    target.save(update_fields=["password"])
    log_action(request.user, AuditLog.Action.UPDATE, target, f"Mot de passe réinitialisé : {target.username}")

    return render(
        request,
        "administration/password_reset_done.html",
        {
            "target": target,
            "employee": employee,
            "temp_password": temp_password,
            "return_url": reverse("organization:employee_detail", args=[employee.pk]),
        },
    )


def _sync_account(employee, acting_user):
    """Le compte de connexion suit l'état de l'employé (un ancien employé ne se connecte plus)."""
    account = employee.user
    if account and account != acting_user and account.is_active != employee.is_active:
        account.is_active = employee.is_active
        account.save(update_fields=["is_active"])


def _apply_employee_role(form, employee):
    """Auto-génère job_title et manager depuis le rôle et le département choisis.
    - job_title  : dérivé du rôle et du département (ex: 'Employé Informatique', 'Manager Informatique')
    - manager    : chef du département sélectionné (Department.head) si employé/stagiaire
    - user.role  : MANAGER ou EMPLOYE selon le rôle sélectionné
    """
    role_choice = form.cleaned_data.get("role", "")
    dept = employee.department or form.cleaned_data.get("department")

    # ── job_title auto-généré ──────────────────────────────────────────────
    ROLE_TITLES = {
        "MANAGER": "Manager",
        "EMPLOYE": "Employé",
        "EMPLOYE_STAGE": "Stagiaire",
    }
    label = ROLE_TITLES.get(role_choice, "Employé")
    if role_choice:
        employee.job_title = f"{label} {dept.name}" if dept else label
    elif not employee.job_title:
        employee.job_title = f"Employé {dept.name}" if dept else "Employé"

    # ── contract_type pour les stagiaires ────────────────────────────────
    if role_choice == "EMPLOYE_STAGE":
        employee.contract_type = "STAGE"
        new_role = "EMPLOYE"
    elif role_choice == "MANAGER":
        new_role = "MANAGER"
    else:
        new_role = "EMPLOYE"

    # ── manager auto = chef de département ───────────────────────────────
    if dept:
        if role_choice == "MANAGER":
            employee.manager = None
            if dept.head != employee:
                dept.head = employee
                dept.save(update_fields=["head"])
        else:
            if getattr(dept, "head", None) and dept.head.pk != employee.pk:
                employee.manager = dept.head
            else:
                employee.manager = None
            if getattr(dept, "head", None) and dept.head.pk == employee.pk:
                dept.head = None
                dept.save(update_fields=["head"])
    else:
        employee.manager = None

    employee.save()

    # ── rôle sur le compte utilisateur lié ───────────────────────────────
    if employee.user_id and employee.user.role not in ("ADMIN", "RH"):
        if employee.user.role != new_role:
            employee.user.role = new_role
            employee.user.save(update_fields=["role"])


@rh_only
def employee_create(request):
    if request.method == "POST":
        form = EmployeeForm(request.POST)
        if form.is_valid():
            employee = form.save(commit=False)
            created_user, was_created = form.save_user_account(employee)
            _apply_employee_role(form, employee)   # sets job_title, manager, saves
            if was_created and created_user:
                log_action(request.user, AuditLog.Action.CREATE, created_user, f"Compte créé : {created_user.username} ({created_user.role})")
            log_action(request.user, AuditLog.Action.CREATE, employee, f"Employé créé : {employee}")
            messages.success(request, f"La fiche de « {employee.full_name} » a été créée.")
            return redirect("organization:employee_detail", pk=employee.pk)
    else:
        form = EmployeeForm()
    return render(request, "organization/employee_form.html", {"form": form, "title": "Nouvel employé", "cancel_url": "organization:employee_list"})


@rh_only
def employee_edit(request, pk):
    employee = get_object_or_404(Employee, pk=pk)
    if request.method == "POST":
        form = EmployeeForm(request.POST, instance=employee)
        if form.is_valid():
            employee = form.save(commit=False)
            created_user, was_created = form.save_user_account(employee)
            _apply_employee_role(form, employee)   # sets job_title, manager, saves
            if was_created and created_user:
                log_action(request.user, AuditLog.Action.CREATE, created_user, f"Compte créé : {created_user.username} ({created_user.role})")
            if "is_active" in form.changed_data:
                _sync_account(employee, request.user)
            log_action(
                request.user, AuditLog.Action.UPDATE, employee,
                f"Employé modifié : {employee} — champs : {changed_fields(form) or 'aucun'}",
            )  # fmt: skip
            messages.success(request, "La fiche a été mise à jour.")
            return redirect("organization:employee_detail", pk=employee.pk)
    else:
        form = EmployeeForm(instance=employee)
    return render(
        request,
        "organization/employee_form.html",
        {"form": form, "title": f"Modifier {employee.full_name}", "cancel_url": "organization:employee_detail", "cancel_arg": employee.pk},
    )


@rh_only
@require_POST
def employee_deactivate(request, pk):
    employee = get_object_or_404(Employee, pk=pk)
    if employee.user_id == request.user.pk:
        messages.error(request, "Vous ne pouvez pas désactiver votre propre fiche.")
    else:
        employee.deactivate()
        _sync_account(employee, request.user)
        log_action(request.user, AuditLog.Action.UPDATE, employee, f"Employé désactivé : {employee}")
        messages.success(request, f"« {employee.full_name} » a été désactivé (date de sortie conservée).")
    return redirect("organization:employee_detail", pk=employee.pk)


@rh_only
@require_GET
def employee_export_csv(request):
    """Export CSV (ouvrable dans Excel) de la liste filtrée (EF-EMP-05)."""
    employees, _ = _filtered_employees(request)
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="employes.csv"'
    response.write("﻿")  # BOM : Excel reconnaît l'UTF-8 (accents)
    writer = csv.writer(response, delimiter=";")
    writer.writerow(["Matricule", "Nom", "Prénom", "E-mail", "Téléphone", "Poste", "Département", "Manager",
                     "Date d'embauche", "Contrat", "Salaire de base", "Actif", "Date de sortie"])  # fmt: skip
    count = 0
    for e in employees:
        writer.writerow([
            e.matricule, e.last_name, e.first_name, e.email, e.phone, e.job_title,
            e.department or "", e.manager.full_name if e.manager else "",
            e.hire_date, e.get_contract_type_display(), e.base_salary,
            "Oui" if e.is_active else "Non", e.exit_date or "",
        ])  # fmt: skip
        count += 1
    log_action(request.user, AuditLog.Action.READ, None, f"Export CSV des employés ({count} lignes)")
    return response


# --------------------------------------------------------------------------- #
# Profil de l'employé connecté
# --------------------------------------------------------------------------- #
@login_required
def my_profile(request):
    employee = request.user.employee_profile
    if employee is None:
        from decimal import Decimal
        from django.utils import timezone
        from organization.models import ContractType, Employee

        employee = Employee.objects.create(
            user=request.user,
            first_name=request.user.first_name or request.user.username,
            last_name=request.user.last_name or "",
            email=request.user.email or f"{request.user.username}@demo.tn",
            job_title="Responsable RH" if request.user.role == "RH" else request.user.get_role_display(),
            hire_date=timezone.localdate(),
            contract_type=ContractType.CDI,
            base_salary=Decimal("0.000"),
            is_active=request.user.is_active,
        )
    return redirect("organization:employee_detail", pk=employee.pk)


@login_required
def my_profile_edit(request):
    employee = request.user.employee_profile
    if employee is None:
        from decimal import Decimal
        from django.utils import timezone
        from organization.models import ContractType, Employee

        employee = Employee.objects.create(
            user=request.user,
            first_name=request.user.first_name or request.user.username,
            last_name=request.user.last_name or "",
            email=request.user.email or f"{request.user.username}@demo.tn",
            job_title="Responsable RH" if request.user.role == "RH" else request.user.get_role_display(),
            hire_date=timezone.localdate(),
            contract_type=ContractType.CDI,
            base_salary=Decimal("0.000"),
            is_active=request.user.is_active,
        )
    if request.method == "POST":
        form = EmployeeSelfForm(request.POST, instance=employee)
        if form.is_valid():
            form.save()
            log_action(request.user, AuditLog.Action.UPDATE, employee, f"Profil mis à jour par l'employé : {changed_fields(form) or 'aucun'}")
            messages.success(request, "Vos informations ont été mises à jour.")
            return redirect("organization:my_profile")
    else:
        form = EmployeeSelfForm(instance=employee)
    return render(request, "organization/form.html", {"form": form, "title": "Mettre à jour mes informations", "cancel_url": "organization:my_profile"})


# --------------------------------------------------------------------------- #
# Départements
# --------------------------------------------------------------------------- #
@rh_or_admin
def department_list(request):
    kind_filter = request.GET.get("kind", "")
    departments = (
        Department.objects.select_related("head")
        .prefetch_related(
            Prefetch("employees", queryset=Employee.objects.filter(is_active=True).order_by("last_name", "first_name"))
        )
        .annotate(headcount=Count("employees", filter=Q(employees__is_active=True)))
    )
    if kind_filter:
        departments = departments.filter(kind=kind_filter)

    departments_count = Department.objects.count()
    dept_count = Department.objects.filter(kind=Department.Kind.DEPARTMENT).count()
    proj_count = Department.objects.filter(kind=Department.Kind.PROJECT).count()
    employees_count = Employee.objects.filter(is_active=True).count()
    managers_count = Employee.objects.filter(is_active=True, user__role="MANAGER").count()
    if managers_count == 0:
        managers_count = Department.objects.filter(head__isnull=False).values("head").distinct().count()

    for d in departments:
        d.member_employees = [e for e in d.employees.all() if not (d.head_id and e.id == d.head_id)]
        d.member_count = len(d.member_employees)

    context = {
        "departments": departments,
        "departments_count": departments_count,
        "dept_count": dept_count,
        "proj_count": proj_count,
        "employees_count": employees_count,
        "managers_count": managers_count,
        "kind_filter": kind_filter,
        "kind_choices": Department.Kind.choices,
    }
    return render(request, "organization/department_list.html", context)


@rh_or_admin
def department_create(request):
    if request.method == "POST":
        form = DepartmentForm(request.POST)
        if form.is_valid():
            department = form.save()
            kind_label = "Projet" if department.is_project else "Département"
            log_action(request.user, AuditLog.Action.CREATE, department, f"{kind_label} créé : {department}")
            messages.success(request, f"Le {kind_label.lower()} « {department} » a été créé.")
            return redirect("organization:department_list")
    else:
        form = DepartmentForm()
    return render(request, "organization/department_form.html", {"form": form, "title": "Nouveau département ou projet", "cancel_url": "organization:department_list"})


@rh_or_admin
def department_detail(request, pk):
    department = get_object_or_404(
        Department.objects.select_related("head", "head__user"),
        pk=pk,
    )
    # Collaborateurs du département hors manager
    employees = department.employees.select_related("user").order_by("last_name", "first_name")
    if department.head_id:
        employees = employees.exclude(pk=department.head_id)

    total_employees = employees.count()
    active_employees = employees.filter(is_active=True).count()
    inactive_employees = total_employees - active_employees

    available_employees = (
        Employee.objects.filter(is_active=True)
        .exclude(department=department)
        .exclude(Q(user__role="ADMIN") | Q(user__is_superuser=True))
        .select_related("department")
        .order_by("last_name", "first_name")
    )
    if department.head_id:
        available_employees = available_employees.exclude(pk=department.head_id)

    context = {
        "department": department,
        "manager": department.head,
        "employees": employees,
        "available_employees": available_employees,
        "total_employees": total_employees,
        "active_employees": active_employees,
        "inactive_employees": inactive_employees,
        "is_rh_or_admin": request.user.is_authenticated and (is_rh(request.user) or getattr(request.user, "is_admin_role", False)),
    }
    return render(request, "organization/department_detail.html", context)


@rh_or_admin
@require_POST
def department_add_employees(request, pk):
    """Affecte un ou plusieurs employés existants à un département ou projet."""
    department = get_object_or_404(Department.objects.select_related("head"), pk=pk)
    employee_ids = request.POST.getlist("employees")
    if not employee_ids:
        messages.warning(request, "Veuillez sélectionner au moins un employé.")
        return redirect("organization:department_detail", pk=department.pk)

    selected = (
        Employee.objects.filter(pk__in=employee_ids, is_active=True)
        .exclude(Q(user__role="ADMIN") | Q(user__is_superuser=True))
    )
    if department.head_id:
        selected = selected.exclude(pk=department.head_id)

    added_count = 0
    for emp in selected:
        emp.department = department
        emp.manager = department.head if (department.head_id and department.head_id != emp.pk) else None
        emp.project_position = request.POST.get(f"position_{emp.pk}", "").strip()
        emp.save()
        log_action(
            request.user,
            AuditLog.Action.UPDATE,
            emp,
            f"Affecté à « {department.name} » ({department.get_kind_display()})",
        )
        added_count += 1

    if added_count:
        plural = "s" if added_count > 1 else ""
        messages.success(request, f"{added_count} employé{plural} ajouté{plural} à « {department.name} ».")
    else:
        messages.info(request, "Aucun employé valide à affecter.")
    return redirect("organization:department_detail", pk=department.pk)


@rh_or_admin
@require_POST
def department_remove_employee(request, pk, emp_pk):
    """Retire un collaborateur d'un département ou projet sans supprimer sa fiche employé."""
    department = get_object_or_404(Department, pk=pk)
    emp = get_object_or_404(Employee, pk=emp_pk, department=department)
    emp.department = None
    emp.manager = None
    emp.project_position = ""
    emp.save()
    log_action(
        request.user,
        AuditLog.Action.UPDATE,
        emp,
        f"Retiré de « {department.name} » ({department.get_kind_display()})",
    )
    messages.success(request, f"« {emp.full_name} » a été retiré de « {department.name} ».")
    return redirect("organization:department_detail", pk=department.pk)


@rh_or_admin
@require_POST
def department_update_member_position(request, pk, emp_pk):
    """Met à jour le poste d'un membre au sein du projet ou département."""
    department = get_object_or_404(Department, pk=pk)
    emp = get_object_or_404(Employee, pk=emp_pk, department=department)
    emp.project_position = request.POST.get("project_position", "").strip()
    emp.save()
    log_action(
        request.user,
        AuditLog.Action.UPDATE,
        emp,
        f"Poste dans « {department.name} » mis à jour : {emp.project_position or 'non défini'}",
    )
    messages.success(request, f"Le poste de « {emp.full_name} » a été mis à jour.")
    return redirect("organization:department_detail", pk=department.pk)


@rh_or_admin
def department_edit(request, pk):
    department = get_object_or_404(Department, pk=pk)
    if request.method == "POST":
        form = DepartmentForm(request.POST, instance=department)
        if form.is_valid():
            department = form.save()
            kind_label = "Projet" if department.is_project else "Département"
            log_action(request.user, AuditLog.Action.UPDATE, department, f"{kind_label} modifié : {department}")
            messages.success(request, f"Le {kind_label.lower()} « {department} » a été mis à jour.")
            return redirect("organization:department_list")
    else:
        form = DepartmentForm(instance=department)
    return render(request, "organization/department_form.html", {"form": form, "title": f"Modifier {department}", "cancel_url": "organization:department_list"})


@rh_or_admin
@require_POST
def department_delete(request, pk):
    department = get_object_or_404(Department, pk=pk)
    name = str(department)
    kind_label = "Projet" if department.is_project else "Département"
    log_action(request.user, AuditLog.Action.DELETE, department, f"{kind_label} supprimé : {name}")
    department.delete()  # les employés restent, sans département (SET_NULL)
    messages.success(request, f"Le {kind_label.lower()} « {name} » a été supprimé.")
    return redirect("organization:department_list")


# --------------------------------------------------------------------------- #
# Contrats
# --------------------------------------------------------------------------- #
def _apply_active_contract(contract):
    """Un contrat en cours met à jour le type de contrat et le salaire de base de l'employé."""
    if contract.status == Contract.Status.ACTIVE:
        employee = contract.employee
        employee.contract_type = contract.contract_type
        employee.base_salary = contract.salary
        employee.save()  # simple_history garde la trace de l'ancien salaire


@rh_only
def contract_create(request, employee_pk):
    employee = get_object_or_404(Employee, pk=employee_pk)
    if request.method == "POST":
        form = ContractForm(request.POST, instance=Contract(employee=employee))
        if form.is_valid():
            contract = form.save()
            _apply_active_contract(contract)
            log_action(request.user, AuditLog.Action.CREATE, contract, f"Contrat créé pour {employee}")
            messages.success(request, "Le contrat a été ajouté.")
            return redirect("organization:employee_detail", pk=employee.pk)
    else:
        form = ContractForm(instance=Contract(employee=employee))
    return render(request, "organization/form.html", {"form": form, "title": f"Nouveau contrat — {employee.full_name}", "cancel_url": "organization:employee_detail", "cancel_arg": employee.pk})


@rh_only
def contract_edit(request, pk):
    contract = get_object_or_404(Contract.objects.select_related("employee"), pk=pk)
    if request.method == "POST":
        form = ContractForm(request.POST, instance=contract)
        if form.is_valid():
            contract = form.save()
            _apply_active_contract(contract)
            log_action(request.user, AuditLog.Action.UPDATE, contract, f"Contrat modifié pour {contract.employee} — champs : {changed_fields(form) or 'aucun'}")
            messages.success(request, "Le contrat a été mis à jour.")
            return redirect("organization:employee_detail", pk=contract.employee_id)
    else:
        form = ContractForm(instance=contract)
    return render(request, "organization/form.html", {"form": form, "title": f"Modifier le contrat — {contract.employee.full_name}", "cancel_url": "organization:employee_detail", "cancel_arg": contract.employee_id})


@rh_only
@require_POST
def contract_end_today(request, pk):
    """Termine un contrat actif à la date d'aujourd'hui (dernier jour)."""
    contract = get_object_or_404(Contract.objects.select_related("employee"), pk=pk)
    if contract.status == Contract.Status.ACTIVE:
        contract.end_date = timezone.localdate()
        contract.status = Contract.Status.ENDED
        contract.save(update_fields=["end_date", "status"])
        log_action(request.user, AuditLog.Action.UPDATE, contract, f"Contrat terminé aujourd'hui : {contract.employee}")
        messages.success(request, f"Le contrat de « {contract.employee.full_name} » a été clôturé à la date d'aujourd'hui.")
    else:
        messages.warning(request, "Ce contrat n'est pas actif.")
    return redirect("organization:employee_detail", pk=contract.employee_id)


# --------------------------------------------------------------------------- #
# Documents (téléchargement sécurisé : droits vérifiés à chaque requête)
# --------------------------------------------------------------------------- #
@rh_only
def document_upload(request, employee_pk):
    employee = get_object_or_404(Employee, pk=employee_pk)
    if request.method == "POST":
        form = DocumentForm(request.POST, request.FILES, instance=Document(employee=employee, uploaded_by=request.user))
        if form.is_valid():
            document = form.save()
            log_action(request.user, AuditLog.Action.CREATE, document, f"Document ajouté : {document.title} ({employee})")
            messages.success(request, f"Le document « {document.title} » a été ajouté avec succès.")
            next_url = request.POST.get("next")
            if next_url:
                return redirect(next_url)
            return redirect("organization:employee_detail", pk=employee.pk)
        else:
            for field, errs in form.errors.items():
                for err in errs:
                    messages.error(request, f"{err}")
            next_url = request.POST.get("next")
            if next_url:
                return redirect(next_url)
    else:
        form = DocumentForm(instance=Document(employee=employee, uploaded_by=request.user))
    return render(request, "organization/form.html", {"form": form, "multipart": True, "title": f"Ajouter un document — {employee.full_name}", "cancel_url": "organization:employee_detail", "cancel_arg": employee.pk})


@login_required
def document_upload_global(request):
    """Ajout d'un document depuis la liste globale.
    - RH/Admin : peuvent choisir n'importe quel employé via le formulaire.
    - Autres rôles : le document est attaché à leur propre profil employé.
    """
    if request.method == "POST":
        is_privileged = request.user.is_rh or request.user.is_admin_role
        if is_privileged:
            employee_id = request.POST.get("employee")
            if not employee_id:
                messages.error(request, "Veuillez sélectionner un collaborateur.")
                return redirect("organization:document_list")
            employee = get_object_or_404(Employee, pk=employee_id)
        else:
            # Non-RH : on attache le document à leur propre profil employé
            employee = get_object_or_404(Employee, user=request.user)

        form = DocumentForm(request.POST, request.FILES, instance=Document(employee=employee, uploaded_by=request.user))
        if form.is_valid():
            document = form.save()
            log_action(request.user, AuditLog.Action.CREATE, document, f"Document ajouté : {document.title} ({employee})")
            messages.success(request, f"Le document « {document.title} » a été ajouté.")
        else:
            for field, errs in form.errors.items():
                for err in errs:
                    messages.error(request, f"{err}")
    return redirect("organization:document_list")


@login_required
def document_download(request, pk):
    document = get_object_or_404(Document.objects.select_related("employee"), pk=pk)
    if not can_view_documents(request.user, document.employee):
        raise PermissionDenied
    log_read(request.user, document, f"Téléchargement : {document.title} ({document.employee})")
    return FileResponse(document.file.open("rb"), as_attachment=True, filename=document.filename)


@login_required
def document_list(request):
    """Liste globale des documents des employés."""
    is_privileged = request.user.is_rh or request.user.is_admin_role

    # Synchroniser les CVs des candidats approuvés (uniquement pour RH/Admin)
    if is_privileged:
        from recruitment.models import Candidate
        cands_with_cv = Candidate.objects.filter(employee__isnull=False, cv_file__isnull=False).exclude(cv_file="")
        for cand in cands_with_cv:
            if not Document.objects.filter(employee=cand.employee, doc_type=Document.DocType.CV).exists():
                Document.objects.create(
                    employee=cand.employee,
                    doc_type=Document.DocType.CV,
                    title=f"CV - {cand.full_name}",
                    file=cand.cv_file,
                )

    if is_privileged:
        documents = Document.objects.select_related("employee", "uploaded_by").order_by("-uploaded_at")
        cin_count = Document.objects.filter(doc_type=Document.DocType.CIN).count()
        diplome_count = Document.objects.filter(doc_type=Document.DocType.DIPLOMA).count()
        cv_count = Document.objects.filter(doc_type=Document.DocType.CV).count()
    else:
        # Manager / Employé : uniquement les documents de leur propre profil employé
        try:
            my_employee = Employee.objects.get(user=request.user)
            documents = Document.objects.filter(employee=my_employee).select_related("employee", "uploaded_by").order_by("-uploaded_at")
        except Employee.DoesNotExist:
            documents = Document.objects.none()
        cin_count = diplome_count = cv_count = 0

    doc_type = request.GET.get("type", "")
    q = request.GET.get("q", "").strip()

    if doc_type:
        documents = documents.filter(doc_type=doc_type)
    if q:
        documents = documents.filter(
            Q(title__icontains=q)
            | Q(employee__first_name__icontains=q)
            | Q(employee__last_name__icontains=q)
            | Q(employee__matricule__icontains=q)
        )

    all_employees = Employee.objects.filter(is_active=True).order_by("first_name", "last_name") if is_privileged else []

    page = Paginator(documents, 15).get_page(request.GET.get("page"))
    return render(
        request,
        "organization/document_list.html",
        {
            "page": page,
            "doc_types": Document.DocType.choices,
            "selected_type": doc_type,
            "q": q,
            "total_count": Document.objects.count() if is_privileged else documents.count(),
            "cin_count": cin_count,
            "diplome_count": diplome_count,
            "cv_count": cv_count,
            "all_employees": all_employees,
            "is_rh": is_privileged,
        },
    )


@rh_or_admin
@require_POST
def document_delete(request, pk):
    document = get_object_or_404(Document.objects.select_related("employee"), pk=pk)
    employee_id = document.employee_id
    log_action(request.user, AuditLog.Action.DELETE, document, f"Document supprimé : {document.title} ({document.employee})")
    document.delete()
    messages.success(request, "Le document a été supprimé.")
    next_url = request.POST.get("next")
    if next_url:
        return redirect(next_url)
    return redirect("organization:employee_detail", pk=employee_id)


# --------------------------------------------------------------------------- #
# Organigramme (EF-ORG-01/02) : API JSON consommée plus tard par D3.js / OrgChart.js
# --------------------------------------------------------------------------- #
@login_required
@require_GET
def org_chart_data(request):
    employees = list(Employee.objects.filter(is_active=True).select_related("department"))
    ids = {e.pk for e in employees}
    children = defaultdict(list)
    for e in employees:
        children[e.manager_id].append(e)

    def node(e, seen):
        return {
            "id": e.pk,
            "name": e.full_name,
            "title": e.job_title,
            "department": e.department.name if e.department else "",
            "children": [node(c, seen | {e.pk}) for c in children.get(e.pk, []) if c.pk not in seen],
        }
    

    # Racines : employés sans manager (ou dont le manager n'est plus actif).
    roots = [node(e, set()) for e in employees if e.manager_id is None or e.manager_id not in ids]
    return JsonResponse({"id": 0, "name": "Organisation", "title": "", "department": "", "children": roots})
@login_required
def org_chart(request):
    """Page de l'organigramme : l'arbre est dessiné côté navigateur à partir de l'API JSON."""
    me = request.user.employee_profile
    return render(request, "organization/org_chart.html", {"me_id": me.pk if me else None})