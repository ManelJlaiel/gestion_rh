from decimal import Decimal

from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.db.models import Q
from django.utils import timezone

from accounts.forms import BootstrapMixin

from .models import Contract, Department, Document, Employee

User = get_user_model()

DATE_WIDGET = forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")
MAX_UPLOAD_MB = 5


class DepartmentForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = Department
        fields = ["kind", "name", "description", "head"]
        widgets = {"description": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["head"].queryset = Employee.objects.filter(is_active=True)
        self.fields["kind"].label = "Type"
        self.fields["kind"].required = False
        self.fields["kind"].initial = Department.Kind.DEPARTMENT
        self.fields["head"].label = "Responsable"

    def clean_kind(self):
        kind = self.cleaned_data.get("kind")
        return kind or Department.Kind.DEPARTMENT


class EmployeeForm(BootstrapMixin, forms.ModelForm):
    # Rôle affiché dans le formulaire (Manager / Employé / Stagiaire).
    # Le poste et le manager sont générés automatiquement depuis le département et le rôle.
    ROLE_CHOICES = [
        ("", "— Sélectionner un rôle —"),
        ("MANAGER", "Manager"),
        ("EMPLOYE", "Employé"),
        ("EMPLOYE_STAGE", "Stagiaire"),
    ]
    role = forms.ChoiceField(
        choices=ROLE_CHOICES,
        required=False,
        label="Rôle",
    )
    cin = forms.CharField(
        label="CIN",
        required=False,
        max_length=150,
        help_text="Numéro de carte d'identité nationale (identifiant de connexion).",
        widget=forms.TextInput(attrs={"placeholder": "Ex: 09876543"}),
    )
    password = forms.CharField(
        label="Mot de passe",
        required=False,
        help_text="Mot de passe de connexion au compte employé.",
        widget=forms.PasswordInput(attrs={"placeholder": "Mot de passe initial", "autocomplete": "new-password"}),
    )

    class Meta:
        model = Employee
        fields = [
            "first_name", "last_name", "email", "phone", "address", "birth_date",
            "job_title", "department", "manager", "hire_date", "contract_type", "base_salary",
            "user", "is_active", "exit_date",
        ]  # fmt: skip
        widgets = {
            "birth_date": DATE_WIDGET,
            "hire_date": DATE_WIDGET,
            "exit_date": DATE_WIDGET,
            "address": forms.Textarea(attrs={"rows": 2}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Poste, manager et date d'embauche (sysdate par défaut) sont gérés automatiquement
        self.fields["job_title"].required = False
        self.fields["manager"].required = False
        self.fields["user"].required = False
        self.fields["hire_date"].required = False
        if not self.instance.pk:
            # À l'ajout, la date d'embauche vaut sysdate et le salaire de base est masqué
            if not self.initial.get("hire_date"):
                self.fields["hire_date"].initial = timezone.localdate()
            self.fields.pop("base_salary", None)

        # Le manager doit être un autre employé actif.
        managers = Employee.objects.filter(is_active=True)
        if self.instance.pk:
            managers = managers.exclude(pk=self.instance.pk)
        self.fields["manager"].queryset = managers

        # Seuls les comptes qui n'ont pas encore de fiche (ou le compte actuel) sont proposés.
        free_users = Q(employee__isnull=True)
        if self.instance.pk and self.instance.user_id:
            free_users |= Q(pk=self.instance.user_id)
        self.fields["user"].queryset = User.objects.filter(free_users).order_by("username")

        # Pré-remplir rôle et CIN depuis le compte lié ou contract_type existant.
        if self.instance.pk:
            if self.instance.user_id:
                self.fields["cin"].initial = self.instance.user.username
                self.fields["password"].widget.attrs["placeholder"] = "Laisser vide pour ne pas modifier"
            if self.instance.contract_type == "STAGE":
                self.fields["role"].initial = "EMPLOYE_STAGE"
            elif self.instance.user_id and self.instance.user.role == "MANAGER":
                self.fields["role"].initial = "MANAGER"
            else:
                self.fields["role"].initial = "EMPLOYE"

    def clean_cin(self):
        return self.cleaned_data.get("cin", "").strip()

    def clean_hire_date(self):
        hire_date = self.cleaned_data.get("hire_date")
        if hire_date:
            return hire_date
        if self.instance.pk and self.instance.hire_date:
            return self.instance.hire_date
        return timezone.localdate()

    def clean(self):
        cleaned_data = super().clean()
        role = cleaned_data.get("role") or self.fields["role"].initial or "EMPLOYE"
        dept = cleaned_data.get("department")
        cin = cleaned_data.get("cin", "").strip()
        password = cleaned_data.get("password") or ""
        selected_user = cleaned_data.get("user")

        if cin:
            for validator in User._meta.get_field("username").validators:
                try:
                    validator(cin)
                except forms.ValidationError as exc:
                    self.add_error("cin", exc)
            qs = User.objects.filter(username__iexact=cin)
            if selected_user:
                qs = qs.exclude(pk=selected_user.pk)
            if qs.exists():
                self.add_error("cin", "Ce numéro CIN est déjà utilisé par un autre compte.")

        if password:
            try:
                validate_password(password, user=selected_user)
            except forms.ValidationError as exc:
                self.add_error("password", exc)

        # Création d'un nouveau compte depuis CIN + Mot de passe si aucun compte existant n'est lié
        if not selected_user:
            if cin and not password:
                self.add_error("password", "Veuillez saisir un mot de passe pour créer le compte d'accès.")
            elif password and not cin:
                self.add_error("cin", "Veuillez renseigner le numéro CIN pour créer le compte d'accès.")

        ROLE_LABELS = {
            "MANAGER": "Manager",
            "EMPLOYE": "Employé",
            "EMPLOYE_STAGE": "Stagiaire",
        }
        label = ROLE_LABELS.get(role, "Employé")

        # Poste auto-généré à partir du rôle et du département
        if role:
            generated_title = f"{label} {dept.name}" if dept else label
            cleaned_data["job_title"] = generated_title
            self.instance.job_title = generated_title
        elif not cleaned_data.get("job_title"):
            generated_title = f"Employé {dept.name}" if dept else "Employé"
            cleaned_data["job_title"] = generated_title
            self.instance.job_title = generated_title

        # Manager auto-assigné = responsable du département
        if dept and getattr(dept, "head", None) and (not self.instance.pk or dept.head.pk != self.instance.pk):
            if role == "MANAGER":
                # Un département ne peut avoir qu'un seul manager
                self.add_error(
                    "department",
                    f"Le département « {dept.name} » a déjà un manager ({dept.head.full_name}). Un département ne peut avoir qu'un seul manager.",
                )
                cleaned_data["manager"] = None
                self.instance.manager = None
            else:
                cleaned_data["manager"] = dept.head
                self.instance.manager = dept.head
        else:
            cleaned_data["manager"] = None
            self.instance.manager = None

        # À la création, attribuer le salaire de base configuré pour le rôle (ou 0.000 par défaut)
        if not self.instance.pk and self.instance.base_salary is None:
            from payroll.models import RoleSalary

            salary_role = "MANAGER" if role == "MANAGER" else "EMPLOYE"
            role_salary = RoleSalary.objects.filter(role=salary_role).first()
            self.instance.base_salary = role_salary.base_salary if role_salary else Decimal("0.000")

        return cleaned_data

    def save_user_account(self, employee):
        """Crée ou met à jour le compte utilisateur associé à partir du CIN et du mot de passe."""
        cin = (self.cleaned_data.get("cin") or "").strip()
        password = self.cleaned_data.get("password") or ""
        user = employee.user

        if user is None and cin and password:
            user = User(
                username=cin,
                first_name=employee.first_name or "",
                last_name=employee.last_name or "",
                email=employee.email or "",
                is_active=employee.is_active,
            )
            user.set_password(password)
            user.save()
            employee.user = user
            return user, True

        if user is not None:
            update_fields = []
            if cin and user.username != cin:
                user.username = cin
                update_fields.append("username")
            if employee.first_name and user.first_name != employee.first_name:
                user.first_name = employee.first_name
                update_fields.append("first_name")
            if employee.last_name and user.last_name != employee.last_name:
                user.last_name = employee.last_name
                update_fields.append("last_name")
            if employee.email and user.email != employee.email:
                user.email = employee.email
                update_fields.append("email")
            if password:
                user.set_password(password)
                update_fields.append("password")
            if update_fields:
                user.save(update_fields=update_fields)
            return user, False

        return None, False

    def save(self, commit=True):
        instance = super().save(commit=False)
        if commit:
            self.save_user_account(instance)
            instance.save()
        return instance


class EmployeeSelfForm(BootstrapMixin, forms.ModelForm):
    """Ce qu'un collaborateur (employé, manager, RH, admin) peut modifier lui-même dans son profil."""

    cin = forms.CharField(
        label="CIN",
        required=False,
        max_length=150,
        help_text="Numéro de carte d'identité nationale (sert aussi d'identifiant de connexion).",
        widget=forms.TextInput(attrs={"placeholder": "Ex: 09876543"}),
    )

    class Meta:
        model = Employee
        fields = ["cin", "first_name", "last_name", "email", "birth_date", "phone", "address"]
        labels = {
            "first_name": "Prénom",
            "last_name": "Nom de famille",
            "email": "Adresse e-mail",
            "birth_date": "Date de naissance",
            "phone": "Numéro de téléphone",
            "address": "Adresse de résidence",
        }
        widgets = {
            "birth_date": DATE_WIDGET,
            "address": forms.Textarea(attrs={"rows": 3}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["first_name"].required = False
        self.fields["last_name"].required = False
        self.fields["email"].required = False
        self.fields["birth_date"].required = False
        self.fields["phone"].required = False
        self.fields["address"].required = False
        if getattr(self.instance, "user_id", None):
            self.fields["cin"].initial = self.instance.user.username
        else:
            self.fields.pop("cin", None)

    def clean_cin(self):
        val = self.cleaned_data.get("cin", "").strip()
        user = getattr(self.instance, "user", None)
        if not val:
            return user.username if user else ""
        for validator in User._meta.get_field("username").validators:
            validator(val)
        if User.objects.filter(username__iexact=val).exclude(pk=self.instance.user_id).exists():
            raise forms.ValidationError("Ce numéro CIN est déjà utilisé par un autre compte.")
        return val

    def clean_first_name(self):
        val = self.cleaned_data.get("first_name", "").strip()
        if not val and self.instance and self.instance.first_name:
            return self.instance.first_name
        return val

    def clean_last_name(self):
        val = self.cleaned_data.get("last_name", "").strip()
        if not val and self.instance and self.instance.last_name:
            return self.instance.last_name
        return val

    def save(self, commit=True):
        instance = super().save(commit=commit)
        if instance.user:
            user = instance.user
            update_fields = []
            cin = self.cleaned_data.get("cin", "").strip() if "cin" in self.cleaned_data else ""
            if cin and user.username != cin:
                user.username = cin
                update_fields.append("username")
            if instance.first_name and user.first_name != instance.first_name:
                user.first_name = instance.first_name
                update_fields.append("first_name")
            if instance.last_name and user.last_name != instance.last_name:
                user.last_name = instance.last_name
                update_fields.append("last_name")
            if instance.email and user.email != instance.email:
                user.email = instance.email
                update_fields.append("email")
            if commit and update_fields:
                user.save(update_fields=update_fields)
        return instance


class ContractForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = Contract
        fields = ["contract_type", "start_date", "end_date", "salary", "status"]
        widgets = {"start_date": DATE_WIDGET, "end_date": DATE_WIDGET}


class DocumentForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = Document
        fields = ["doc_type", "title", "file"]

    def clean_file(self):
        file = self.cleaned_data["file"]
        if file.size > MAX_UPLOAD_MB * 1024 * 1024:
            raise forms.ValidationError(f"Le fichier dépasse {MAX_UPLOAD_MB} Mo.")
        return file
