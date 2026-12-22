from datetime import date, datetime, time
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Q, Sum, Value
from django.db.models.functions import Concat
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from audit.models import AuditLog, log_action
from leaves.models import LeaveRequest, LeaveType
from organization.models import Department, Employee

from .models import Attendance



@login_required
def attendance_dashboard(request):
    """Tableau de bord : Pointage des présences & Suivi des congés."""
    user = request.user
    if not (user.is_admin_role or user.role == "RH" or user.role == "MANAGER"):
        my_employee = getattr(user, "employee_profile", None)
        today = timezone.localdate()
        now_time = timezone.localtime().time()
        work_start = getattr(settings, "WORK_START_TIME", time(9, 0))
        work_end = getattr(settings, "WORK_END_TIME", time(17, 0))
        is_late = now_time > work_start
        is_past_5pm = now_time >= work_end
        clock_in_status = Attendance.Status.LATE if is_late else Attendance.Status.PRESENT

        my_today_attendance = (
            Attendance.objects.filter(employee=my_employee, date=today).first()
            if my_employee else None
        )
        status_filter = request.GET.get("status", "").strip().upper()
        attendances_qs = (
            Attendance.objects.filter(employee=my_employee).order_by("-date")
            if my_employee else Attendance.objects.none()
        )
        all_attendances = list(attendances_qs)
        present_count = sum(1 for a in all_attendances if a.status == Attendance.Status.PRESENT)
        late_count = sum(1 for a in all_attendances if a.status == Attendance.Status.LATE)
        absent_count = sum(1 for a in all_attendances if a.status == Attendance.Status.ABSENT)

        if status_filter in Attendance.Status.values:
            attendances = [a for a in all_attendances if a.status == status_filter]
        else:
            attendances = all_attendances

        return render(
            request,
            "attendance/employee_dashboard.html",
            {
                "my_employee": my_employee,
                "today": today,
                "my_today_attendance": my_today_attendance,
                "attendances": attendances,
                "total_records": len(all_attendances),
                "present_count": present_count,
                "late_count": late_count,
                "absent_count": absent_count,
                "selected_status": status_filter,
                "is_late": is_late,
                "is_past_5pm": is_past_5pm,
                "clock_in_status": clock_in_status,
            },
        )

    date_str = request.GET.get("date", "")
    try:
        selected_date = datetime.strptime(date_str, "%Y-%m-%d").date() if date_str else timezone.localdate()
    except ValueError:
        selected_date = timezone.localdate()

    dept_id = request.GET.get("department", "")
    role_filter = request.GET.get("role", "")
    q = request.GET.get("q", "").strip()

    # Tous les employés soumis au pointage (employés, managers, RH). L'Admin ne pointe pas.
    employees = (
        Employee.objects.filter(is_active=True)
        .exclude(Q(user__role="ADMIN") | Q(user__is_superuser=True))
        .select_related("department", "user")
        .prefetch_related("headed_departments")
        .order_by("last_name", "first_name")
    )

    # ── MANAGER : voit tous les employés du/des département(s) qu'il gère ──
    is_manager = user.role == "MANAGER" and not user.is_admin_role
    manager_department = None
    if is_manager:
        my_emp = getattr(user, "employee_profile", None)
        if my_emp:
            managed_depts = list(my_emp.headed_departments.all())
            if my_emp.department and my_emp.department not in managed_depts:
                managed_depts.append(my_emp.department)
            manager_department = my_emp.headed_departments.first() or my_emp.department
            dept_ids = [d.id for d in managed_depts]
            employees = employees.filter(
                Q(department_id__in=dept_ids)
                | Q(headed_departments__id__in=dept_ids)
                | Q(manager=my_emp)
            ).distinct()
        else:
            employees = employees.none()

    if dept_id and dept_id.isdigit() and not is_manager:
        employees = employees.filter(
            Q(department_id=dept_id) | Q(headed_departments__id=dept_id)
        ).distinct()
    if role_filter:
        employees = employees.filter(user__role=role_filter)
    if q:
        employees = employees.annotate(
            full_name_concat=Concat("first_name", Value(" "), "last_name")
        )
        q_filter = (
            Q(first_name__icontains=q)
            | Q(last_name__icontains=q)
            | Q(full_name_concat__icontains=q)
            | Q(matricule__icontains=q)
            | Q(user__username__icontains=q)
        )
        if q.isdigit():
            q_filter |= Q(id=int(q))
        employees = employees.filter(q_filter)

    attendances_map = {
        att.employee_id: att
        for att in Attendance.objects.filter(date=selected_date)
    }

    active_leaves_map = {
        lr.employee_id: lr
        for lr in LeaveRequest.objects.filter(
            status=LeaveRequest.Status.APPROVED,
            start_date__lte=selected_date,
            end_date__gte=selected_date,
        ).select_related("leave_type")
    }

    # Cumul annuel des congés par employé (toute l'année en cours)
    leaves_this_year = LeaveRequest.objects.filter(
        status=LeaveRequest.Status.APPROVED,
        start_date__year=selected_date.year,
    ).values("employee_id").annotate(total=Sum("days_count"))

    yearly_taken_map = {item["employee_id"]: item["total"] for item in leaves_this_year}

    # Quota annuel par défaut défini par l'admin (Paramètres -> Types de congés, ex: 30 j pour Congé annuel)
    annual_leave_type = (
        LeaveType.objects.filter(name__icontains="annuel").first()
        or LeaveType.objects.filter(annual_days__gt=0).first()
    )
    default_annual = annual_leave_type.annual_days if annual_leave_type else 30

    now_time = timezone.localtime().time()
    work_start = getattr(settings, "WORK_START_TIME", time(9, 0))
    work_end = getattr(settings, "WORK_END_TIME", time(17, 0))
    is_late = now_time > work_start
    is_past_5pm = now_time >= work_end
    clock_in_class = "btn-warning" if is_late else "btn-primary"
    clock_in_status = Attendance.Status.LATE if is_late else Attendance.Status.PRESENT

    rows = []
    present_count = 0
    late_count = 0
    absent_count = 0
    on_leave_count = 0

    for emp in employees:
        att = attendances_map.get(emp.id)
        current_leave = active_leaves_map.get(emp.id)

        # Total des jours pris cette année
        days_taken = yearly_taken_map.get(emp.id, 0)

        # Quota annuel fixé par l'admin (selon le type de congé ou le quota standard 30 j/an)
        if current_leave and current_leave.leave_type and current_leave.leave_type.annual_days > 0:
            annual_limit = current_leave.leave_type.annual_days
        else:
            annual_limit = default_annual

        remaining_days = max(0, annual_limit - days_taken)
        is_limit_reached = (days_taken >= annual_limit) if annual_limit > 0 else False

        is_auto_absent = False
        status_code = ""
        status_display = ""

        if current_leave:
            on_leave_count += 1
            status_code = "LEAVE"
            status_display = "En congé"
        elif att:
            if att.status == Attendance.Status.PRESENT:
                present_count += 1
                status_code = "PRESENT"
                status_display = "Présent"
            elif att.status == Attendance.Status.LATE:
                late_count += 1
                status_code = "LATE"
                status_display = "En retard"
            elif att.status == Attendance.Status.ABSENT:
                absent_count += 1
                status_code = "ABSENT"
                status_display = "Absent"
        elif not current_leave and ((selected_date == timezone.localdate() and is_past_5pm) or (selected_date < timezone.localdate())):
            absent_count += 1
            is_auto_absent = True
            status_code = "AUTO_ABSENT"
            status_display = "Absent"
        elif selected_date == timezone.localdate():
            status_code = "PENDING"
            status_display = "En attente"
        else:
            absent_count += 1
            status_code = "ABSENT"
            status_display = "Absent"

        headed_names = [d.name for d in emp.headed_departments.all()]
        department_display = emp.department.name if emp.department else (", ".join(headed_names) if headed_names else "")

        rows.append({
            "employee": emp,
            "department_display": department_display,
            "attendance": att,
            "on_leave": bool(current_leave),
            "leave": current_leave,
            "days_taken": days_taken,
            "annual_limit": annual_limit,
            "remaining_days": remaining_days,
            "is_limit_reached": is_limit_reached,
            "is_auto_absent": is_auto_absent,
            "status_code": status_code,
            "status_display": status_display,
            "role_display": emp.user.get_role_display() if emp.user else "Employé",
            "role": emp.user.role if emp.user else "EMPLOYE",
        })

    my_employee = getattr(user, "employee_profile", None)
    my_today_attendance = Attendance.objects.filter(employee=my_employee, date=timezone.localdate()).first() if my_employee else None

    from accounts.models import User as UserModel
    # Managers only see their own department; no dept filter needed for them.
    departments = Department.objects.all().order_by("name") if not is_manager else Department.objects.none()
    leave_types = LeaveType.objects.all().order_by("name")
    roles = UserModel.Role.choices  # [('EMPLOYE', 'Employé'), ('MANAGER', 'Manager'), …]

    context = {
        "selected_date": selected_date,
        "is_today": selected_date == timezone.localdate(),
        "is_past_5pm": is_past_5pm,
        "clock_in_class": clock_in_class,
        "clock_in_status": clock_in_status,
        "is_late": is_late,
        "can_manage_attendance": user.is_admin_role or user.role == "RH",
        "rows": rows,
        "departments": departments,
        "leave_types": leave_types,
        "roles": roles,
        "selected_dept": dept_id,
        "selected_role": role_filter,
        "q": q,
        "total_employees": employees.count(),
        "present_count": present_count,
        "late_count": late_count,
        "absent_count": absent_count,
        "on_leave_count": on_leave_count,
        "my_today_attendance": my_today_attendance,
        "my_employee": my_employee,
        "is_manager_view": is_manager,
        "manager_department": manager_department,
    }
    return render(request, "attendance/dashboard.html", context)


@login_required
@require_POST
def mark_attendance(request):
    """Enregistre ou met à jour le pointage (Présent / En retard / Absent / Fin de journée)."""
    user = request.user
    emp_id = request.POST.get("employee_id")
    status = request.POST.get("status")
    action = request.POST.get("action", "check_in")  # "check_in" | "check_out"
    date_str = request.POST.get("date", "")
    next_url = request.POST.get("next") or (f"/pointage/?date={date_str}" if date_str else None)

    try:
        target_date = datetime.strptime(date_str, "%Y-%m-%d").date() if date_str else timezone.localdate()
    except ValueError:
        target_date = timezone.localdate()

    if (not emp_id and user.employee_profile) or (user.employee_profile and str(emp_id) == str(user.employee_profile.id)):
        employee = user.employee_profile
    else:
        if not (user.is_admin_role or user.role == "RH" or user.role == "MANAGER"):
            messages.error(request, "Vous n'avez pas l'autorisation de modifier ce pointage.")
            return redirect(next_url or "attendance:dashboard")
        employee = get_object_or_404(Employee, pk=emp_id)

    now_time = timezone.localtime().time()

    # ── CHECK-OUT (fin de journée) ──────────────────────────────────────────
    if action == "check_out":
        att = Attendance.objects.filter(employee=employee, date=target_date).first()
        if att:
            att.check_out_time = now_time
            att.save(update_fields=["check_out_time"])
            log_action(user, AuditLog.Action.UPDATE, att,
                       f"Fin de journée de {employee.full_name} le {target_date:%d/%m/%Y} : {now_time:%H:%M}")
            messages.success(request, f"Fin de journée enregistrée pour {employee.full_name} à {now_time:%H:%M}.")
        else:
            messages.warning(request, "Aucun pointage d'arrivée trouvé pour aujourd'hui.")
        return redirect(next_url or f"/pointage/?date={target_date}")

    # ── CHECK-IN (arrivée) ─────────────────────────────────────────────────
    if not status:
        work_start = getattr(settings, "WORK_START_TIME", time(9, 0))
        status = Attendance.Status.PRESENT if now_time <= work_start else Attendance.Status.LATE

    if status not in Attendance.Status.values:
        messages.error(request, "Statut de pointage invalide.")
        return redirect(next_url or f"/pointage/?date={target_date}")

    notes = request.POST.get("notes", "").strip()[:255]
    defaults = {
        "status": status,
        "check_in_time": now_time if status in (Attendance.Status.PRESENT, Attendance.Status.LATE) else None,
    }
    if notes:
        defaults["notes"] = notes

    attendance, created = Attendance.objects.update_or_create(
        employee=employee,
        date=target_date,
        defaults=defaults,
    )

    log_action(
        user,
        AuditLog.Action.UPDATE if not created else AuditLog.Action.CREATE,
        attendance,
        f"Pointage de {employee.full_name} le {target_date:%d/%m/%Y} : {attendance.get_status_display()}",
    )
    messages.success(request, f"Pointage de {employee.full_name} enregistré : {attendance.get_status_display()}.")
    return redirect(next_url or f"/pointage/?date={target_date}")


@login_required
@require_POST
def add_leave(request):
    """Enregistre une demande ou attribution de congé pour un employé."""
    user = request.user
    emp_profile = getattr(user, "employee_profile", None)
    is_rh_admin = user.is_admin_role or user.role == "RH"
    next_url = request.POST.get("next") or request.META.get("HTTP_REFERER")

    if not is_rh_admin:
        if not emp_profile:
            messages.error(request, "Aucun profil employé n'est associé à votre compte.")
            return redirect(next_url or "home")
        employee = emp_profile
    else:
        emp_id = request.POST.get("employee_id")
        if not emp_id and emp_profile:
            emp_id = emp_profile.id
        if not emp_id:
            messages.error(request, "Aucun profil employé n'est associé à cette demande.")
            return redirect(next_url or "attendance:dashboard")
        employee = get_object_or_404(Employee, pk=emp_id)

    leave_type_id = request.POST.get("leave_type_id")
    start_date_str = request.POST.get("start_date")
    end_date_str = request.POST.get("end_date")
    reason = request.POST.get("reason", "").strip()

    leave_type = get_object_or_404(LeaveType, pk=leave_type_id)
    fallback_redirect = next_url or ("attendance:dashboard" if is_rh_admin else "home")

    try:
        start_date = datetime.strptime(start_date_str, "%Y-%m-%d").date()
        end_date = datetime.strptime(end_date_str, "%Y-%m-%d").date()
    except (ValueError, TypeError):
        messages.error(request, "Dates de congé invalides.")
        return redirect(fallback_redirect)

    if end_date < start_date:
        messages.error(request, "La date de fin ne peut pas précéder la date de début.")
        return redirect(fallback_redirect)

    days_count = (end_date - start_date).days + 1
    status = LeaveRequest.Status.APPROVED if is_rh_admin else LeaveRequest.Status.PENDING

    leave = LeaveRequest.objects.create(
        employee=employee,
        leave_type=leave_type,
        start_date=start_date,
        end_date=end_date,
        days_count=days_count,
        status=status,
        reason=reason,
    )

    doc_file = request.FILES.get("justificatif") or request.FILES.get("document")
    if doc_file:
        from organization.models import Document
        Document.objects.create(
            employee=employee,
            doc_type=Document.DocType.OTHER,
            title=f"Justificatif congé {leave_type.name} ({start_date:%d/%m/%Y})",
            file=doc_file,
            uploaded_by=user,
        )

    log_action(
        user,
        AuditLog.Action.CREATE,
        leave,
        f"Congé pour {employee.full_name} : {leave_type.name} du {start_date:%d/%m} au {end_date:%d/%m} ({days_count} j)",
    )
    if is_rh_admin:
        messages.success(request, f"Congé enregistré pour {employee.full_name} ({days_count} jour{'s' if days_count > 1 else ''}).")
        if not next_url:
            return redirect(f"/pointage/?date={start_date}")
    else:
        messages.success(request, f"Votre demande de congé ({days_count} jour{'s' if days_count > 1 else ''}) a été enregistrée avec succès.")

    return redirect(fallback_redirect)
