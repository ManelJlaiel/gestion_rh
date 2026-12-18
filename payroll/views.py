from decimal import Decimal

from django.contrib import messages
from django.db.models import Avg, Sum
from django.shortcuts import redirect, render

from accounts.permissions import rh_or_admin
from organization.models import Department, Employee

from .models import PayrollRate, RoleSalary


@rh_or_admin
def payroll_dashboard(request):
    """Tableau de bord de la paie, masse salariale et paramétrage des salaires par rôle."""
    if request.method == "POST" and (getattr(request.user, "is_admin_role", False) or request.user.role == "RH"):
        action = request.POST.get("action")
        if action == "update_role_salaries":
            try:
                mgr_sal = Decimal(request.POST.get("salary_manager", "3200").replace(",", "."))
                rh_sal = Decimal(request.POST.get("salary_rh", "2600").replace(",", "."))
                emp_sal = Decimal(request.POST.get("salary_employee", "1800").replace(",", "."))

                RoleSalary.objects.update_or_create(role="MANAGER", defaults={"base_salary": mgr_sal})
                RoleSalary.objects.update_or_create(role="RH", defaults={"base_salary": rh_sal})
                RoleSalary.objects.update_or_create(role="EMPLOYE", defaults={"base_salary": emp_sal})

                # Synchroniser la rémunération des employés actifs selon leur rôle
                Employee.objects.filter(is_active=True, user__role="MANAGER").update(base_salary=mgr_sal)
                Employee.objects.filter(is_active=True, user__role="RH").update(base_salary=rh_sal)
                Employee.objects.filter(is_active=True).exclude(user__role__in=["MANAGER", "RH"]).update(base_salary=emp_sal)

                messages.success(request, "Les salaires par rôle ont été mis à jour et synchronisés avec succès.")
            except Exception as e:
                messages.error(request, f"Erreur lors de la mise à jour des salaires : {e}")
            return redirect("payroll:dashboard")

    employees = (
        Employee.objects.filter(is_active=True)
        .select_related("department", "user")
        .order_by("last_name", "first_name")
    )

    stats = employees.aggregate(
        total_payroll=Sum("base_salary"),
        avg_salary=Avg("base_salary"),
    )
    total_payroll = stats["total_payroll"] or Decimal("0.000")
    avg_salary = stats["avg_salary"] or Decimal("0.000")

    # Décompte par rôle demandé
    managers_count = employees.filter(user__role="MANAGER").count()
    hrs_count = employees.filter(user__role="RH").count()
    employees_count = employees.exclude(user__role__in=["MANAGER", "RH"]).count()

    # Salaires par rôle configurés
    role_salaries = {s.role: s.base_salary for s in RoleSalary.objects.all()}

    # Taux CNSS en vigueur
    cnss_rate_obj = PayrollRate.objects.filter(code=PayrollRate.Code.CNSS).first()
    cnss_pct = cnss_rate_obj.rate if cnss_rate_obj else Decimal("9.18")

    # Grille de taux enregistrée
    rates = PayrollRate.objects.all().order_by("code", "lower_bound")

    rows = []
    for emp in employees:
        base = emp.base_salary or Decimal("0.000")
        cnss_deduction = (base * (cnss_pct / Decimal("100"))).quantize(Decimal("0.001"))
        taxable_salary = base - cnss_deduction
        role = emp.user.role if emp.user else "EMPLOYE"
        role_label = emp.user.get_role_display() if emp.user else "Employé"
        rows.append({
            "employee": emp,
            "role": role,
            "role_display": role_label,
            "base_salary": base,
            "cnss_deduction": cnss_deduction,
            "taxable_salary": taxable_salary,
        })

    return render(
        request,
        "payroll/dashboard.html",
        {
            "rows": rows,
            "total_payroll": total_payroll,
            "avg_salary": avg_salary,
            "total_employees": employees.count(),
            "managers_count": managers_count,
            "hrs_count": hrs_count,
            "employees_count": employees_count,
            "role_salaries": role_salaries,
            "departments": Department.objects.all().order_by("name"),
            "cnss_pct": cnss_pct,
            "rates": rates,
        },
    )
