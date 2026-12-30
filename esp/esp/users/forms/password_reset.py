

from django import forms
from django.contrib.auth.forms import SetPasswordForm
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from esp.users.models import ESPUser
from django.utils.html import conditional_escape, mark_safe
from esp.utils.forms import BootstrapFormMixin, FormWithRequiredCss, SizedCharField

__all__ = ['PasswordResetForm', 'BootstrapSetPasswordForm', 'UserPasswdForm']

class PasswordResetForm(BootstrapFormMixin, forms.Form):

    email     = forms.EmailField(max_length=75, required=False,
                                 help_text="(e.g. yourname@example.org)")

    username  = forms.CharField(max_length=30, required=False,
                                help_text = '(Case sensitive)')


    def clean_username(self):
        if self.cleaned_data['username'].strip() == '': return ''

        try:
            user = ESPUser.objects.get(username=self.cleaned_data['username'])
        except ESPUser.DoesNotExist:
            raise forms.ValidationError(f"User '{self.cleaned_data['username']}' does not exist.")

        return self.cleaned_data['username'].strip()

    def clean_email(self):
        if self.cleaned_data['email'].strip() == '':
            return ''

        if len(ESPUser.objects.filter(email__iexact=self.cleaned_data['email']).values('id')[:1])>0:
            return self.cleaned_data['email'].strip()

        raise forms.ValidationError(f'No user has email {self.cleaned_data["email"]}')

    def clean(self):
        cleaned_data = super().clean()
        # Check the raw input rather than cleaned_data: a field that failed its
        # own validation is dropped from cleaned_data, but it wasn't left blank.
        if self.data.get('email', '').strip() == '' and \
           self.data.get('username', '').strip() == '':
            raise forms.ValidationError("You need to specify something.")
        return cleaned_data

class BootstrapSetPasswordForm(BootstrapFormMixin, SetPasswordForm):
    pass

class UserPasswdForm(FormWithRequiredCss):
    password = SizedCharField(length=12, max_length=32, widget=forms.PasswordInput(), label="Current password")
    newpasswd = SizedCharField(length=12, min_length=8, max_length=32, widget=forms.PasswordInput(), label="New password")
    newpasswdconfirm = SizedCharField(length=12, min_length=8, max_length=32, widget=forms.PasswordInput(), label="Confirm new password")

    def __init__(self, user, *args, **kwargs):
        self.user = user
        super().__init__(*args, **kwargs)

    def clean_password(self):
        if self.user is None:
            raise forms.ValidationError('Error: Not logged in.')
        current_passwd = self.cleaned_data['password']
        if not self.user.check_password(current_passwd):
            raise forms.ValidationError(mark_safe('As a security measure, please enter your <strong>current</strong> password.'))
        return current_passwd

    def clean_newpasswdconfirm(self):
        new_passwd = self.cleaned_data['newpasswdconfirm'].strip()

        if not 'newpasswd' in self.cleaned_data:
            raise forms.ValidationError('Invalid password; confirmation failed')

        if self.cleaned_data['newpasswd'] != new_passwd:
            raise forms.ValidationError('Password and confirmation are not equal.')

        if new_passwd == self.cleaned_data.get('password'):
            raise forms.ValidationError('New password cannot be the same as the current password.')
        try:
            validate_password(new_passwd, self.user)
        except ValidationError as e:
            raise forms.ValidationError(e.messages[0])
        return new_passwd
