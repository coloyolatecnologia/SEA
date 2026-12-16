from django import forms
from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from django.contrib.auth.forms import AdminPasswordChangeForm, ReadOnlyPasswordHashField
from django.contrib.auth.password_validation import validate_password

from assessments.models import (
    AcademicGroup,
    Exam,
    ExamAuditLog,
    ExamList,
    ExamMedia,
    ExamSection,
    Question,
    Student,
    StudentAnswer,
    Subject,
    Submission,
    User,
)


class StaffUserCreationForm(forms.ModelForm):
    password1 = forms.CharField(label="Contraseña", widget=forms.PasswordInput)
    password2 = forms.CharField(label="Confirmar contraseña", widget=forms.PasswordInput)

    class Meta:
        model = User
        fields = (
            "email",
            "first_name",
            "last_name",
            "role",
            "subjects",
            "academic_groups",
            "is_active",
            "is_superuser",
        )

    def clean_password2(self):
        password1 = self.cleaned_data.get("password1")
        password2 = self.cleaned_data.get("password2")
        if password1 and password2 and password1 != password2:
            raise forms.ValidationError("Las contraseñas no coinciden.")
        if password2:
            validate_password(password2, self.instance)
        return password2

    def save(self, commit=True):
        user = super().save(commit=False)
        user.set_password(self.cleaned_data["password1"])
        if commit:
            user.save()
        return user


class StaffUserChangeForm(forms.ModelForm):
    password = ReadOnlyPasswordHashField(
        label="Contraseña",
        help_text="Usa «Cambiar contraseña» para establecer una nueva.",
    )

    class Meta:
        model = User
        fields = "__all__"


class StaffUserPasswordChangeForm(AdminPasswordChangeForm):
    pass


class StaffUserAdmin(UserAdmin):
    form = StaffUserChangeForm
    add_form = StaffUserCreationForm
    change_password_form = StaffUserPasswordChangeForm
    list_display = ("email", "first_name", "last_name", "role", "is_active", "is_staff")
    list_filter = ("role", "is_active", "is_superuser")
    search_fields = ("email", "first_name", "last_name")
    ordering = ("email",)
    readonly_fields = ("last_login", "created_at")
    filter_horizontal = ("groups", "user_permissions", "subjects", "academic_groups")
    fieldsets = (
        (None, {"fields": ("email", "password")}),
        ("Datos personales", {"fields": ("first_name", "last_name", "role", "subjects", "academic_groups")}),
        (
            "Permisos",
            {
                "fields": (
                    "is_active",
                    "is_superuser",
                    "groups",
                    "user_permissions",
                )
            },
        ),
        ("Fechas", {"fields": ("last_login", "created_at")}),
    )
    add_fieldsets = (
        (
            None,
            {
                "classes": ("wide",),
                "fields": (
                    "email",
                    "first_name",
                    "last_name",
                    "role",
                    "subjects",
                    "academic_groups",
                    "password1",
                    "password2",
                    "is_active",
                    "is_superuser",
                ),
            },
        ),
    )


class StudentAdmin(admin.ModelAdmin):
    list_display = ("id_number_display", "full_name", "grade", "section", "created_at")
    search_fields = ("id_number", "first_name", "last_name")
    list_filter = ("grade", "section")
    fields = ("id_number", "first_name", "last_name", "grade", "section", "created_at")
    readonly_fields = ("created_at",)


class SectionInline(admin.TabularInline):
    model = ExamSection
    extra = 0
    fields = ("title", "description", "order_index")


class QuestionInline(admin.TabularInline):
    model = Question
    extra = 0
    fields = ("section", "order_index", "question_type", "prompt_content", "max_points", "correct_answer_payload")


class MediaInline(admin.TabularInline):
    model = ExamMedia
    extra = 0
    fields = ("section", "question", "media_type", "title", "url", "file", "order_index")


class RosterInline(admin.TabularInline):
    model = ExamList
    extra = 0
    fields = ("cedula", "is_used")
    autocomplete_fields = ("cedula",)


class SubmissionInline(admin.TabularInline):
    model = Submission
    extra = 0
    fields = ("student", "is_test", "tested_by", "status", "is_late", "submitted_at", "final_score", "feedback")
    readonly_fields = ("submitted_at",)


class AcademicGroupAdmin(admin.ModelAdmin):
    list_display = ("level", "grade", "section", "subjects", "order_index")
    list_filter = ("level", "grade")
    search_fields = ("level", "grade", "section", "subjects")


class SubjectAdmin(admin.ModelAdmin):
    list_display = ("name", "english_name", "level", "order_index")
    list_filter = ("level",)
    search_fields = ("name", "english_name", "slug")


class ExamAdmin(admin.ModelAdmin):
    list_display = (
        "title",
        "subject",
        "grade",
        "section",
        "max_score",
        "state",
        "creator",
        "start_window",
        "is_manually_locked",
        "deleted_at",
        "trash_expires_at",
        "purged_at",
    )
    list_filter = ("state", "is_manually_locked", "allow_late_submissions", "grade", "section", "deleted_at", "purged_at")
    search_fields = ("title", "subject", "creator__email")
    readonly_fields = (
        "link_token",
        "created_at",
        "deployed_at",
        "deleted_at",
        "deleted_by",
        "trash_expires_at",
        "purged_at",
        "restored_at",
        "restored_by",
    )
    fields = (
        "title",
        "subject",
        "grade",
        "section",
        "state",
        "creator",
        "link_token",
        "start_window",
        "end_window",
        "duration_minutes",
        "max_score",
        "allow_late_submissions",
        "is_manually_locked",
        "deployed_at",
        "deleted_at",
        "deleted_by",
        "trash_expires_at",
        "purged_at",
        "restored_at",
        "restored_by",
        "created_at",
    )
    inlines = (SectionInline, QuestionInline, MediaInline, RosterInline, SubmissionInline)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


class ExamAuditLogAdmin(admin.ModelAdmin):
    list_display = ("occurred_at", "action", "exam", "actor")
    list_filter = ("action", "occurred_at")
    search_fields = ("exam__title", "actor__email")
    readonly_fields = ("exam", "action", "actor", "occurred_at", "metadata")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


class ExamSectionAdmin(admin.ModelAdmin):
    list_display = ("title", "exam", "order_index")
    search_fields = ("title", "exam__title")
    list_filter = ("exam",)


class QuestionAdmin(admin.ModelAdmin):
    list_display = ("exam", "section", "order_index", "question_type", "prompt_content")
    search_fields = ("prompt_content", "exam__title")
    list_filter = ("question_type",)


class ExamMediaAdmin(admin.ModelAdmin):
    list_display = ("title", "media_type", "exam", "section", "question", "order_index")
    search_fields = ("title", "url", "exam__title")
    list_filter = ("media_type",)


class ExamListAdmin(admin.ModelAdmin):
    list_display = ("exam", "cedula", "is_used")
    search_fields = ("cedula__id_number", "cedula__first_name", "exam__title")
    autocomplete_fields = ("cedula",)


class SubmissionAdmin(admin.ModelAdmin):
    list_display = (
        "exam",
        "student",
        "is_test",
        "tested_by",
        "status",
        "is_late",
        "submitted_at",
        "raw_earned_points",
        "raw_max_points",
        "target_max_score",
        "final_score",
    )
    list_filter = ("is_test", "status", "is_late")
    search_fields = ("student__id_number", "student__first_name", "tested_by__email", "exam__title")


class StudentAnswerAdmin(admin.ModelAdmin):
    list_display = ("submission", "question", "last_saved_at")
    search_fields = ("submission__student__id_number", "question__prompt_content")


admin.site.register(User, StaffUserAdmin)
admin.site.register(AcademicGroup, AcademicGroupAdmin)
admin.site.register(Subject, SubjectAdmin)
admin.site.register(Student, StudentAdmin)
admin.site.register(Exam, ExamAdmin)
admin.site.register(ExamAuditLog, ExamAuditLogAdmin)
admin.site.register(ExamSection, ExamSectionAdmin)
admin.site.register(Question, QuestionAdmin)
admin.site.register(ExamMedia, ExamMediaAdmin)
admin.site.register(ExamList, ExamListAdmin)
admin.site.register(Submission, SubmissionAdmin)
admin.site.register(StudentAnswer, StudentAnswerAdmin)
