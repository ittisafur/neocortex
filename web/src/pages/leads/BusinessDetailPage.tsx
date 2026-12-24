import { useEffect, useRef } from "react";
import { useSearchParams } from "react-router-dom";
import { DetailGridSkeleton, Skeleton } from "@/components/ui/skeleton";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { JobStatusBanner } from "@/features/leads/JobStatusBanner";
import { AnglesTab } from "@/features/leads/detail/AnglesTab";
import { BusinessTab } from "@/features/leads/detail/BusinessTab";
import { ContactsTab } from "@/features/leads/detail/ContactsTab";
import { DetailsTab } from "@/features/leads/detail/DetailsTab";
import { LeadHeader } from "@/features/leads/detail/LeadHeader";
import { PitchTab } from "@/features/leads/detail/PitchTab";
import { QualificationTab } from "@/features/leads/detail/QualificationTab";
import { ServicesTab } from "@/features/leads/detail/ServicesTab";
import { type LeadTabProps, useLeadDetail } from "@/features/leads/detail/useLeadDetail";

/** In the order a lead is worked: decide, open, sell, write, reach, then background. */
const TABS = [
  { value: "qualification", label: "Qualification", View: QualificationTab },
  { value: "angles", label: "Angles", View: AnglesTab, count: (p: LeadTabProps) => p.brief?.angles?.length },
  { value: "services", label: "Services", View: ServicesTab, count: (p: LeadTabProps) => p.brief?.services?.length },
  { value: "pitch", label: "Pitch", View: PitchTab },
  { value: "contacts", label: "Contacts", View: ContactsTab, count: (p: LeadTabProps) => p.data.contacts.length },
  { value: "business", label: "Business analysis", View: BusinessTab },
  { value: "details", label: "Details", View: DetailsTab },
] as const;

export function BusinessDetailPage() {
  const lead = useLeadDetail();
  const [params, setParams] = useSearchParams();
  const asked = params.get("tab");
  const tab = TABS.some((t) => t.value === asked) ? (asked as string) : TABS[0].value;

  function openTab(value: string) {
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        next.set("tab", value);
        return next;
      },
      { replace: true },
    );
  }

  // On a phone the tabs scroll sideways: keep the open one in view.
  const tabBar = useRef<HTMLDivElement>(null);
  const loaded = Boolean(lead.detail.data);
  useEffect(() => {
    tabBar.current
      ?.querySelector('[data-state="active"]')
      ?.scrollIntoView({ block: "nearest", inline: "center" });
  }, [tab, loaded]);

  // A finished pitch opens where it can be read.
  const wasWriting = useRef<string | null>(null);
  useEffect(() => {
    if (wasWriting.current && !lead.writingAngleId && !lead.actionError && !lead.jobFailed) {
      openTab("pitch");
    }
    wasWriting.current = lead.writingAngleId;
  }, [lead.writingAngleId]);

  if (lead.detail.isPending) {
    return (
      <div className="space-y-6">
        <Skeleton className="h-8 w-64" />
        <DetailGridSkeleton className="gap-4 lg:grid-cols-2" />
      </div>
    );
  }
  if (lead.detail.isError || !lead.detail.data?.business) {
    return (
      <p className="text-sm text-muted-foreground">
        {lead.detail.isError ? "This lead could not be loaded. Try again." : "Lead not found."}
      </p>
    );
  }

  const props: LeadTabProps = { lead, data: lead.detail.data, brief: lead.brief };
  return (
    <div className="space-y-6">
      <LeadHeader {...props} />
      {lead.actionError ? (
        <p role="alert" className="text-sm text-destructive">
          {lead.actionError}
        </p>
      ) : null}
      {lead.activeJob ? (
        <JobStatusBanner title={lead.jobLabel} job={lead.activeJob} onDismiss={lead.dismissJob} />
      ) : null}

      <Tabs value={tab} onValueChange={openTab} className="gap-4">
        <div ref={tabBar} className="-mx-1 overflow-x-auto px-1">
          <TabsList variant="line" className="w-max">
            {TABS.map((t) => {
              const count = "count" in t ? t.count(props) : undefined;
              return (
                <TabsTrigger key={t.value} value={t.value}>
                  {t.label}
                  {count ? <span className="text-xs text-muted-foreground">{count}</span> : null}
                </TabsTrigger>
              );
            })}
          </TabsList>
        </div>
        {TABS.map(({ value, View }) => (
          <TabsContent key={value} value={value}>
            <View {...props} />
          </TabsContent>
        ))}
      </Tabs>
    </div>
  );
}
