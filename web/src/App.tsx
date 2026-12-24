import { BrowserRouter, Navigate, Route, Routes, useParams } from "react-router-dom";
import { RequireAuth } from "@/components/layout/RequireAuth";
import { HomePage } from "@/pages/HomePage";
import { DigestPage } from "@/pages/insights/DigestPage";
import { FunnelPage } from "@/pages/insights/FunnelPage";
import { SegmentsPage } from "@/pages/insights/SegmentsPage";
import { ProfilesPage } from "@/pages/knowledge/ProfilesPage";
import { DocumentsPage } from "@/pages/knowledge/DocumentsPage";
import { SearchPage } from "@/pages/knowledge/SearchPage";
import { IcpsPage } from "@/pages/knowledge/IcpsPage";
import { CampaignsPage } from "@/pages/leads/CampaignsPage";
import { CampaignDetailPage } from "@/pages/leads/CampaignDetailPage";
import { BusinessesPage } from "@/pages/leads/BusinessesPage";
import { BusinessDetailPage } from "@/pages/leads/BusinessDetailPage";
import { LoginPage } from "@/pages/LoginPage";
import { SettingsPage } from "@/pages/settings/SettingsPage";
import { UsersPage } from "@/pages/settings/UsersPage";
import { BookingsPage } from "@/pages/voice/BookingsPage";
import { CallsPage } from "@/pages/voice/CallsPage";
import { DialPage } from "@/pages/voice/DialPage";
import { QueuePage } from "@/pages/voice/QueuePage";

/** Remount the lead page when the id changes so job, error, and call state cannot leak. */
function LeadDetailRoute() {
  const { id } = useParams();
  return <BusinessDetailPage key={id} />;
}

export function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route path="/login" element={<LoginPage />} />
        <Route element={<RequireAuth />}>
          <Route index element={<HomePage />} />

          <Route path="knowledge/profiles" element={<ProfilesPage />} />
          <Route path="knowledge/documents" element={<DocumentsPage />} />
          <Route path="knowledge/search" element={<SearchPage />} />
          <Route path="knowledge/icps" element={<IcpsPage />} />

          <Route path="leads/campaigns" element={<CampaignsPage />} />
          <Route path="leads/campaigns/:id" element={<CampaignDetailPage />} />
          <Route path="leads/businesses" element={<BusinessesPage />} />
          <Route path="leads/businesses/:id" element={<LeadDetailRoute />} />

          <Route path="voice/dial" element={<DialPage />} />
          <Route path="voice/queue" element={<QueuePage />} />
          <Route path="voice/calls" element={<CallsPage />} />
          <Route path="voice/bookings" element={<BookingsPage />} />

          <Route path="insights/funnel" element={<FunnelPage />} />
          <Route path="insights/segments" element={<SegmentsPage />} />
          <Route path="insights/digest" element={<DigestPage />} />

          <Route path="settings" element={<SettingsPage />} />
          <Route path="settings/users" element={<UsersPage />} />
        </Route>
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </BrowserRouter>
  );
}
