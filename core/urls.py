from django.urls import path

from .ops_views import OpsDashboardView
from .member_views import (
    FamilyMemberCreateView,
    FamilyMemberDeleteView,
    FamilyMemberListView,
    FamilyMemberMoveView,
    FamilyMemberUpdateView,
)
from .views import (
    AccountDeleteView,
    AvatarUploadView,
    DashboardView,
    DataExportView,
    FaviconRedirectView,
    GoogleSiteVerificationView,
    HealthCheckView,
    InviteMembersView,
    LandingPageView,
    ManageSubscriptionView,
    ManifestView,
    OfflineView,
    OnboardingCompleteView,
    OnboardingInviteView,
    OnboardingPlanView,
    OnboardingRedirectView,
    OnboardingSignupView,
    PrivacyPolicyView,
    ProfileView,
    ResendVerificationView,
    RobotsTxtView,
    SendInviteView,
    ServiceWorkerView,
    SitemapXmlView,
    TermsOfServiceView,
    UpgradeRequiredView,
    UpgradeToFamilyView,
    VerifyEmailConfirmView,
    VerifyEmailPendingView,
    WeeklyDigestToggleView,
)

app_name = "core"

urlpatterns = [
    path("", LandingPageView.as_view(), name="landing"),
    path("dashboard/", DashboardView.as_view(), name="dashboard"),
    path("upgrade/", UpgradeRequiredView.as_view(), name="upgrade_required"),
    path("upgrade/start/", UpgradeToFamilyView.as_view(), name="upgrade_start"),
    path("onboarding/", OnboardingRedirectView.as_view(), name="onboarding"),
    path("onboarding/signup/", OnboardingSignupView.as_view(), name="onboarding_signup"),
    path("onboarding/invite/", OnboardingInviteView.as_view(), name="onboarding_invite"),
    path("onboarding/plan/", OnboardingPlanView.as_view(), name="onboarding_plan"),
    path("onboarding/complete/", OnboardingCompleteView.as_view(), name="onboarding_complete"),
    path("family/", FamilyMemberListView.as_view(), name="member_list"),
    path("family/add/", FamilyMemberCreateView.as_view(), name="member_create"),
    path("family/<int:pk>/edit/", FamilyMemberUpdateView.as_view(), name="member_update"),
    path("family/<int:pk>/delete/", FamilyMemberDeleteView.as_view(), name="member_delete"),
    path("family/<int:pk>/move/<str:direction>/", FamilyMemberMoveView.as_view(), name="member_move"),
    path("invite/", InviteMembersView.as_view(), name="invite_members"),
    path("invite/send/", SendInviteView.as_view(), name="send_invite"),
    path("profile/", ProfileView.as_view(), name="profile"),
    path("profile/avatar/", AvatarUploadView.as_view(), name="avatar_upload"),
    path("profile/export/", DataExportView.as_view(), name="data_export"),
    path("profile/delete/", AccountDeleteView.as_view(), name="account_delete"),
    path("profile/manage-subscription/", ManageSubscriptionView.as_view(), name="manage_subscription"),
    path("profile/weekly-digest/", WeeklyDigestToggleView.as_view(), name="weekly_digest_toggle"),
    path("verify-email/", VerifyEmailPendingView.as_view(), name="verify_email_pending"),
    path("verify-email/resend/", ResendVerificationView.as_view(), name="resend_verification"),
    path("verify-email/<uidb64>/<token>/", VerifyEmailConfirmView.as_view(), name="verify_email_confirm"),
    path("privacy/", PrivacyPolicyView.as_view(), name="privacy_policy"),
    path("terms/", TermsOfServiceView.as_view(), name="terms_of_service"),
    path("ops/", OpsDashboardView.as_view(), name="ops_dashboard"),
    path("healthz/", HealthCheckView.as_view(), name="health_check"),
    path("robots.txt", RobotsTxtView.as_view(), name="robots_txt"),
    # Browsers request /favicon.ico on their own regardless of the <link
    # rel="icon"> in base.html; without this it 404s (#451).
    path(
        "favicon.ico",
        FaviconRedirectView.as_view(),
        name="favicon",
    ),
    path("sitemap.xml", SitemapXmlView.as_view(), name="sitemap_xml"),
    path("google6daa5175f98eb867.html", GoogleSiteVerificationView.as_view(), name="google_site_verification"),
    # PWA install support (#506). sw.js must live at the site root so its
    # scope covers the whole app, not just wherever it happened to be served
    # from — see ServiceWorkerView.
    path("manifest.webmanifest", ManifestView.as_view(), name="manifest"),
    path("sw.js", ServiceWorkerView.as_view(), name="service_worker"),
    path("offline/", OfflineView.as_view(), name="offline"),
]
