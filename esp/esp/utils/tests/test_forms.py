from django import forms
from django.test import TestCase

from esp.utils.forms import BootstrapFormMixin


class SampleForm(BootstrapFormMixin, forms.Form):
    half_width_fields = ('name',)

    name = forms.CharField(help_text='Your name')
    agree = forms.BooleanField(required=False)
    token = forms.CharField(required=False, widget=forms.HiddenInput)

    def clean(self):
        raise forms.ValidationError('<b>Form problem</b>')


class BootstrapFormMixinTest(TestCase):
    def test_renders_bootstrap_markup_instead_of_table_rows(self):
        html = str(SampleForm())
        self.assertNotIn('<tr', html)
        self.assertInHTML('<label class="form-check-label" for="id_agree">Agree</label>', html)
        self.assertInHTML('<div class="form-text" id="id_name_helptext">Your name</div>', html)
        self.assertEqual(html.count('name="token"'), 1)
        self.assertEqual(html.count('col-md-6'), 1)

    def test_shows_field_and_form_errors(self):
        html = str(SampleForm({'name': ''}))
        self.assertIn('form-control is-invalid', html)
        self.assertIn('id="id_name_error"', html)
        self.assertIn('alert alert-danger', html)
        self.assertIn('&lt;b&gt;Form problem&lt;/b&gt;', html)
