from datetime import date
from decimal import Decimal

from django import forms
from django.utils import timezone

from accounts.forms import StyledFormMixin
from expenses.models import (
    Budget,
    Comment,
    Expense,
    ExpenseCategory,
    Group,
    RecurringExpense,
    Settlement,
    SplitType,
)


class GroupForm(StyledFormMixin, forms.ModelForm):
    remove_image = forms.BooleanField(required=False, label='Remove current group image')

    class Meta:
        model = Group
        fields = ('name', 'group_type', 'description', 'image')
        widgets = {
            'name': forms.TextInput(attrs={'placeholder': 'e.g. Goa Trip, Flatmates, Office Lunch'}),
            'description': forms.Textarea(attrs={'rows': 3, 'placeholder': 'Optional notes about this group...'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._style_fields()


class ExpenseForm(StyledFormMixin, forms.ModelForm):
    remove_receipt = forms.BooleanField(required=False, label='Remove existing receipt')

    class Meta:
        model = Expense
        fields = ('title', 'amount', 'category', 'date', 'group', 'paid_by', 'split_type', 'description', 'receipt')
        widgets = {
            'title': forms.TextInput(attrs={'placeholder': 'e.g. Dinner at Fisherman Cove'}),
            'amount': forms.NumberInput(attrs={'step': '0.01', 'min': '0.01', 'placeholder': '0.00'}),
            'date': forms.DateInput(attrs={'type': 'date'}),
            'description': forms.Textarea(attrs={'rows': 2, 'placeholder': 'Optional details, bill items, or notes...'}),
        }

    def __init__(self, *args, user=None, group_queryset=None, payer_queryset=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['group'].required = False
        self.fields['group'].empty_label = 'Direct Expense (No Group)'
        if group_queryset is not None:
            self.fields['group'].queryset = group_queryset
        if payer_queryset is not None:
            self.fields['paid_by'].queryset = payer_queryset
        if not self.instance.pk and not self.initial.get('date'):
            self.initial['date'] = timezone.localdate()
        if not self.instance.pk and user and not self.initial.get('paid_by'):
            self.initial['paid_by'] = user.id
        self._style_fields()


class SettlementForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = Settlement
        fields = ('payer', 'receiver', 'amount', 'group', 'payment_method', 'payment_date', 'notes')
        widgets = {
            'amount': forms.NumberInput(attrs={'step': '0.01', 'min': '0.01', 'placeholder': '0.00'}),
            'payment_date': forms.DateInput(attrs={'type': 'date'}),
            'notes': forms.TextInput(attrs={'placeholder': 'Optional UPI ref, note, or remark'}),
        }

    def __init__(self, *args, user_queryset=None, group_queryset=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['group'].required = False
        self.fields['group'].empty_label = 'Direct Settlement (No Group)'
        if user_queryset is not None:
            self.fields['payer'].queryset = user_queryset
            self.fields['receiver'].queryset = user_queryset
        if group_queryset is not None:
            self.fields['group'].queryset = group_queryset
        if not self.initial.get('payment_date'):
            self.initial['payment_date'] = timezone.localdate()
        self._style_fields()

    def clean(self):
        cleaned = super().clean()
        payer = cleaned.get('payer')
        receiver = cleaned.get('receiver')
        amount = cleaned.get('amount')
        if payer and receiver and payer.id == receiver.id:
            raise forms.ValidationError('Payer and receiver cannot be the same person.')
        if amount is not None and amount <= Decimal('0.00'):
            raise forms.ValidationError('Settlement amount must be greater than zero.')
        return cleaned


class CommentForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = Comment
        fields = ('body',)
        widgets = {
            'body': forms.Textarea(attrs={'rows': 2, 'placeholder': 'Write a comment or clarify a bill item...'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._style_fields()


class BudgetForm(StyledFormMixin, forms.ModelForm):
    month_input = forms.CharField(
        label='Month',
        widget=forms.TextInput(attrs={'type': 'month'}),
    )

    class Meta:
        model = Budget
        fields = ('category', 'amount')
        widgets = {
            'amount': forms.NumberInput(attrs={'step': '0.01', 'min': '0.01', 'placeholder': '15000.00'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.initial.get('month_input'):
            today = timezone.localdate()
            self.initial['month_input'] = f'{today.year:04d}-{today.month:02d}'
        self._style_fields()

    def clean_month_input(self):
        raw = self.cleaned_data['month_input'].strip()
        try:
            year_s, month_s = raw.split('-')
            return date(int(year_s), int(month_s), 1)
        except Exception as exc:
            raise forms.ValidationError('Select a valid month (YYYY-MM).') from exc


class RecurringExpenseForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = RecurringExpense
        fields = ('title', 'amount', 'category', 'frequency', 'start_date', 'end_date', 'group', 'paid_by', 'split_type', 'description')
        widgets = {
            'title': forms.TextInput(attrs={'placeholder': 'e.g. Monthly Apartment Rent, Wi-Fi Bill'}),
            'amount': forms.NumberInput(attrs={'step': '0.01', 'min': '0.01', 'placeholder': '0.00'}),
            'start_date': forms.DateInput(attrs={'type': 'date'}),
            'end_date': forms.DateInput(attrs={'type': 'date'}),
            'description': forms.Textarea(attrs={'rows': 2, 'placeholder': 'Optional recurring note...'}),
        }

    def __init__(self, *args, user=None, group_queryset=None, payer_queryset=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['group'].required = False
        self.fields['group'].empty_label = 'Direct Recurring Expense (No Group)'
        self.fields['end_date'].required = False
        if group_queryset is not None:
            self.fields['group'].queryset = group_queryset
        if payer_queryset is not None:
            self.fields['paid_by'].queryset = payer_queryset
        if not self.initial.get('start_date'):
            self.initial['start_date'] = timezone.localdate()
        if user and not self.initial.get('paid_by'):
            self.initial['paid_by'] = user.id
        self._style_fields()

    def clean(self):
        cleaned = super().clean()
        start = cleaned.get('start_date')
        end = cleaned.get('end_date')
        if start and end and end < start:
            raise forms.ValidationError('End date cannot be earlier than start date.')
        return cleaned


class ExpenseFilterForm(StyledFormMixin, forms.Form):
    q = forms.CharField(required=False, widget=forms.TextInput(attrs={'placeholder': 'Search title or notes...'}))
    category = forms.ChoiceField(
        required=False,
        choices=[('', 'All Categories')] + list(ExpenseCategory.choices),
    )
    group = forms.ModelChoiceField(required=False, queryset=Group.objects.none(), empty_label='All Groups')
    paid_by = forms.ModelChoiceField(required=False, queryset=None, empty_label='Anyone')
    date_from = forms.DateField(required=False, widget=forms.DateInput(attrs={'type': 'date'}))
    date_to = forms.DateField(required=False, widget=forms.DateInput(attrs={'type': 'date'}))
    min_amount = forms.DecimalField(required=False, min_value=0, widget=forms.NumberInput(attrs={'step': '0.01', 'placeholder': 'Min'}))
    max_amount = forms.DecimalField(required=False, min_value=0, widget=forms.NumberInput(attrs={'step': '0.01', 'placeholder': 'Max'}))

    def __init__(self, *args, group_queryset=None, user_queryset=None, **kwargs):
        super().__init__(*args, **kwargs)
        if group_queryset is not None:
            self.fields['group'].queryset = group_queryset
        if user_queryset is not None:
            self.fields['paid_by'].queryset = user_queryset
        self._style_fields()
