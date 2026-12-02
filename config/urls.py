from django.contrib import admin
from django.urls import path
from fhir_agent import views

urlpatterns = [
    path("", views.workspace_view, name="workspace"),
    path("submit/", views.submit_report_view, name="submit_report"),
    path("run-dropfolder/", views.run_dropfolder_agent_view, name="run_dropfolder"),
    path("submissions/<uuid:pk>/fhir-json/", views.download_fhir_bundle_view, name="fhir_bundle_json"),
    path("submissions/<uuid:pk>/decoded-pdf/", views.decoded_pdf_roundtrip_view, name="decoded_pdf_roundtrip"),
    path("download-questions-docx/", views.download_companion_docx_view, name="download_questions_docx"),
    path("download-project-zip/", views.download_project_zip_view, name="download_project_zip"),
    path("api/submissions/", views.api_submissions_list, name="api_submissions"),
    path("admin/", admin.site.urls),
]
