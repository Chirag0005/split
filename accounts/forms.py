from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import AuthenticationForm, PasswordChangeForm, UserCreationForm

from .models import Profile

User = get_user_model()


class StyledFormMixin:
    """Apply consistent Tailwind input classes across form fields."""

    base_input_class = (
        'w-full rounded-xl border border-[#E6D7CC] bg-[#FFFDF9] px-3.5 py-2.5 text-sm text-stone-900 '
        'placeholder:text-stone-400 focus:border-[#9F1239] focus:outline-none focus:ring-4 '
        'focus:ring-[#9F1239]/10 transition'
    )

    def _style_fields(self):
        for field in self.fields.values():
            widget = field.widget
            if isinstance(widget, (forms.CheckboxInput, forms.RadioSelect, forms.CheckboxSelectMultiple)):
                continue
            existing = widget.attrs.get('class', '')
            if isinstance(widget, forms.FileInput):
                widget.attrs['class'] = (
                    f'{existing} block w-full text-sm text-stone-600 file:mr-4 file:rounded-lg '
                    'file:border-0 file:bg-[#F5ECE4] file:px-3.5 file:py-2 file:text-xs '
                    'file:font-semibold file:text-[#4C0519] hover:file:bg-[#EADBD0] cursor-pointer'
                ).strip()
            else:
                widget.attrs['class'] = f'{existing} {self.base_input_class}'.strip()


class RegisterForm(StyledFormMixin, UserCreationForm):
    first_name = forms.CharField(max_length=150, required=True, label='First name')
    last_name = forms.CharField(max_length=150, required=False, label='Last name')
    email = forms.EmailField(required=True, label='Email address')

    class Meta:
        model = User
        fields = ('username', 'first_name', 'last_name', 'email')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['username'].widget.attrs['placeholder'] = 'e.g. rahul_sharma'
        self.fields['first_name'].widget.attrs['placeholder'] = 'Rahul'
        self.fields['last_name'].widget.attrs['placeholder'] = 'Sharma'
        self.fields['email'].widget.attrs['placeholder'] = 'rahul@example.com'
        self.fields['password1'].widget.attrs['placeholder'] = 'Minimum 8 characters'
        self.fields['password2'].widget.attrs['placeholder'] = 'Re-enter password'
        self._style_fields()

    def clean_email(self):
        email = self.cleaned_data['email'].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError('An account with this email address already exists.')
        return email

    def clean_username(self):
        username = self.cleaned_data['username'].strip()
        if User.objects.filter(username__iexact=username).exists():
            raise forms.ValidationError('This username is already taken.')
        return username


class LoginForm(StyledFormMixin, AuthenticationForm):
    username = forms.CharField(
        label='Username or Email',
        widget=forms.TextInput(attrs={'placeholder': 'Enter username or email', 'autofocus': True}),
    )
    password = forms.CharField(
        label='Password',
        widget=forms.PasswordInput(attrs={'placeholder': 'Enter your password'}),
    )
    remember_me = forms.BooleanField(required=False, initial=True, label='Keep me signed in')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._style_fields()


class UserUpdateForm(StyledFormMixin, forms.ModelForm):
    email = forms.EmailField(required=True)

    class Meta:
        model = User
        fields = ('username', 'first_name', 'last_name', 'email')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._style_fields()

    def clean_username(self):
        username = self.cleaned_data['username'].strip()
        if User.objects.filter(username__iexact=username).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError('This username is already taken.')
        return username

    def clean_email(self):
        email = self.cleaned_data['email'].strip().lower()
        if User.objects.filter(email__iexact=email).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError('This email address is already in use.')
        return email


class ProfileUpdateForm(StyledFormMixin, forms.ModelForm):
    remove_avatar = forms.BooleanField(required=False, label='Remove current profile picture')

    class Meta:
        model = Profile
        fields = ('avatar', 'bio', 'currency_symbol')
        widgets = {
            'bio': forms.TextInput(attrs={'placeholder': 'Short note or UPI handle (optional)'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._style_fields()


class StyledPasswordChangeForm(StyledFormMixin, PasswordChangeForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._style_fields()
