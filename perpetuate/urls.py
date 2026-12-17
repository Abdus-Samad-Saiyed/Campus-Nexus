"""URL routing for PERPETUATE academic legacy & study archive."""

from django.urls import path

from perpetuate.views import (
    archive_index_view,
    contribute_resource_view,
    create_study_list_view,
    delete_study_list_view,
    download_attachment_view,
    export_resources_view,
    preview_attachment_view,
    moderation_action_view,
    moderation_dashboard_view,
    propose_alias_view,
    report_resource_view,
    resource_detail_view,
    study_lists_view,
    subject_options_partial,
    toggle_like_view,
    toggle_list_item_view,
    trailblazers_view,
    unlock_access_view,
    unlock_signin_view,
)

app_name = 'perpetuate'

urlpatterns = [
    path('', archive_index_view, name='archive_index'),
    path('unlock/', unlock_access_view, name='unlock_access'),
    path('unlock/signin/', unlock_signin_view, name='unlock_signin'),
    path('subjects-partial/', subject_options_partial, name='subject_options_partial'),
    path('export/', export_resources_view, name='export_resources'),
    path('contribute/', contribute_resource_view, name='contribute'),
    path('trailblazers/', trailblazers_view, name='trailblazers'),
    path('lists/', study_lists_view, name='study_lists'),
    path('lists/create/', create_study_list_view, name='create_study_list'),
    path('lists/<uuid:list_id>/delete/', delete_study_list_view, name='delete_study_list'),
    path('aliases/propose/', propose_alias_view, name='propose_alias'),
    path('moderation/', moderation_dashboard_view, name='moderation'),
    path('moderation/action/', moderation_action_view, name='moderation_action'),
    path('resources/<uuid:resource_id>/', resource_detail_view, name='resource_detail'),
    path('resources/<uuid:resource_id>/like/', toggle_like_view, name='toggle_like'),
    path('resources/<uuid:resource_id>/list-toggle/', toggle_list_item_view, name='toggle_list_item'),
    path('resources/<uuid:resource_id>/report/', report_resource_view, name='report_resource'),
    path('attachments/<int:attachment_id>/preview/', preview_attachment_view, name='preview_attachment'),
    path('attachments/<int:attachment_id>/download/', download_attachment_view, name='download_attachment'),
]
