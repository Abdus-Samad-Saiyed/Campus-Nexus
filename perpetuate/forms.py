"""Django forms for PERPETUATE resource contributions, alias proposals, study lists, and moderation."""

from django import forms

from perpetuate.models import (
    BRANCH_CHOICES,
    CONTRIBUTION_TYPE_CHOICES,
    EXAM_TYPE_CHOICES,
    ResourceContribution,
    ResourceReport,
    Subject,
    SubjectAlias,
)
from perpetuate.services.upload_service import validate_gdrive_url


SEMESTER_OPTIONAL_CHOICES = [('', '— Select Semester (Core Only) —')] + [
    (str(i), f'Semester {i} (Year {(i + 1) // 2})') for i in range(1, 9)
]

SCOPE_CATEGORY_CHOICES = [
    ('CORE', 'Branch Semester Course (Core / Lab / Project)'),
    ('ELECTIVE', 'Elective (Unbound to Year/Sem)'),
    ('MISC', 'Miscellaneous / Unsure of Category (Admin will sort)'),
]


class ResourceSubmissionForm(forms.ModelForm):
    """Multi-category submission form supporting files, Google Drive links, electives, and Misc."""

    title = forms.CharField(max_length=180, required=False, label="Custom title (optional)",
                            widget=forms.TextInput(attrs={"class": "form-control"}))

    scope_category = forms.ChoiceField(
        choices=SCOPE_CATEGORY_CHOICES,
        initial='CORE',
        widget=forms.RadioSelect(attrs={'class': 'form-check-input'}),
    )
    semester = forms.ChoiceField(
        choices=SEMESTER_OPTIONAL_CHOICES,
        required=False,
        widget=forms.Select(attrs={'class': 'form-select'}),
    )
    subject = forms.ModelChoiceField(
        queryset=Subject.objects.filter(is_active=True).order_by('code', 'title'),
        required=False,
        empty_label='— Select Canonical Subject —',
        widget=forms.Select(attrs={'class': 'form-select'}),
    )

    class Meta:
        model = ResourceContribution
        fields = [
            'title',
            'contribution_type',
            'exam_type',
            'academic_year_label',
            'branch',
            'semester',
            'subject',
            'description',
            'external_gdrive_url',
            'is_anonymous',
        ]
        widgets = {
            'contribution_type': forms.Select(attrs={'class': 'form-select'}),
            'exam_type': forms.Select(attrs={'class': 'form-select'}),
            'academic_year_label': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'e.g. 2025 or 2024-25',
            }),
            'branch': forms.Select(attrs={'class': 'form-select'}),
            'description': forms.Textarea(attrs={
                'class': 'form-control',
                'rows': 3,
                'placeholder': 'Helpful context: professor, syllabus coverage, legibility notes...',
            }),
            'external_gdrive_url': forms.URLInput(attrs={
                'class': 'form-control',
                'placeholder': 'https://drive.google.com/file/d/... (optional for >100 MB bundles)',
            }),
            'is_anonymous': forms.CheckboxInput(attrs={'class': 'form-check-input', 'role': 'switch'}),
        }

    def clean_external_gdrive_url(self):
        raw = self.cleaned_data.get('external_gdrive_url', '')
        ok, err, cleaned = validate_gdrive_url(raw)
        if not ok:
            raise forms.ValidationError(err)
        return cleaned

    def clean(self):
        cleaned = super().clean()
        scope_cat = cleaned.get('scope_category') or 'CORE'
        subject = cleaned.get('subject')
        sem_raw = cleaned.get('semester')
        branch = cleaned.get('branch') or 'ALL'
        ctype = cleaned.get('contribution_type')

        if scope_cat == 'MISC':
            misc_subject = Subject.objects.filter(course_kind='MISC', is_active=True).first()
            if not misc_subject:
                raise forms.ValidationError('Miscellaneous bucket is unavailable. Contact an administrator.')
            cleaned['subject'] = misc_subject
            cleaned['resolved_semester'] = None
            cleaned['resolved_is_elective'] = False
            cleaned['resolved_is_miscellaneous'] = True
        else:
            if not subject:
                self.add_error('subject', 'Please choose a canonical subject or select Miscellaneous.')
                return cleaned
            if subject.course_kind == 'MISC':
                cleaned['resolved_semester'] = None
                cleaned['resolved_is_elective'] = False
                cleaned['resolved_is_miscellaneous'] = True
            elif subject.is_elective or scope_cat == 'ELECTIVE':
                cleaned['resolved_semester'] = None
                cleaned['resolved_is_elective'] = True
                cleaned['resolved_is_miscellaneous'] = False
            else:
                if not sem_raw:
                    self.add_error('semester', 'Please choose a semester (1-8) for semester-bound subjects.')
                else:
                    cleaned['resolved_semester'] = int(sem_raw)
                cleaned['resolved_is_elective'] = False
                cleaned['resolved_is_miscellaneous'] = False

        # Non-PYQ contributions default exam_type cleanly if unspecified
        if ctype != 'PYQ' and not cleaned.get('exam_type'):
            cleaned['exam_type'] = 'OTHER'

        if not cleaned.get('title') and cleaned.get('subject'):
            subject_title = cleaned['subject'].title
            kind = dict(CONTRIBUTION_TYPE_CHOICES).get(ctype, 'Study material')
            exam = cleaned.get('exam_type')
            assessment = dict(EXAM_TYPE_CHOICES).get(exam) if exam and exam != 'OTHER' else ''
            year = cleaned.get('academic_year_label')
            suffix = ' · '.join(part for part in (kind, assessment, year) if part)
            cleaned['title'] = f'{subject_title[:177 - len(suffix)]} · {suffix}'

        if branch not in dict(BRANCH_CHOICES):
            cleaned['branch'] = 'ALL'
        return cleaned


class AliasProposalForm(forms.Form):
    subject = forms.ModelChoiceField(
        queryset=Subject.objects.filter(is_active=True).exclude(course_kind='MISC').order_by('code', 'title'),
        empty_label='— Choose Canonical Subject —',
        widget=forms.Select(attrs={'class': 'form-select'}),
    )
    alias = forms.CharField(
        max_length=100,
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'placeholder': 'e.g. DAA, TOC, DELD, BDSM',
        }),
    )


class StudyListCreateForm(forms.Form):
    name = forms.CharField(
        max_length=80,
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'placeholder': 'e.g. 5th Sem Midsem Prep',
        }),
    )


class ResourceReportForm(forms.ModelForm):
    class Meta:
        model = ResourceReport
        fields = ['reason', 'details']
        widgets = {
            'reason': forms.Select(attrs={'class': 'form-select'}),
            'details': forms.Textarea(attrs={
                'class': 'form-control',
                'rows': 3,
                'placeholder': 'Explain what is illicit, incorrect, broken, or miscategorized...',
            }),
        }


class MiscRecategorizeForm(forms.Form):
    subject = forms.ModelChoiceField(
        queryset=Subject.objects.filter(is_active=True).exclude(course_kind='MISC').order_by('code', 'title'),
        widget=forms.Select(attrs={'class': 'form-select form-select-sm'}),
    )
    branch = forms.ChoiceField(
        choices=BRANCH_CHOICES,
        widget=forms.Select(attrs={'class': 'form-select form-select-sm'}),
    )
    semester = forms.ChoiceField(
        choices=[('', 'Elective / No Sem')] + [(str(i), f'Sem {i}') for i in range(1, 9)],
        required=False,
        widget=forms.Select(attrs={'class': 'form-select form-select-sm'}),
    )
