import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { ContactJakeCall } from "@/features/leads/detail/ContactJakeCall";
import {
  ContactPerson,
  shownContacts,
  type ContactRow,
} from "@/features/leads/detail/ContactPeople";
import type { LeadTabProps } from "@/features/leads/detail/useLeadDetail";

export function ContactsTab({ lead, data, brief }: LeadTabProps) {
  const contacts = (data.contacts ?? []) as ContactRow[];
  const businessPhone = data.business.phone || "";
  const rows = shownContacts(contacts, businessPhone);
  const named = rows.some((row) => row.named);
  const opener = data.dossier?.call_opener || "";
  const pitchOpener = brief?.pitch?.call_opener || "";
  const searchNote = data.enrichment?.summary?.trim();

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="font-display text-xl font-semibold tracking-tight">Who to reach</h2>
          <p className="mt-1 text-sm text-muted-foreground">
            People at this business, main contact first, then the shop phone.
          </p>
        </div>
        {lead.canSpend && named ? (
          <Button type="button" disabled={lead.busy} onClick={lead.findContacts}>
            {lead.busy ? "Working…" : "Find contacts"}
          </Button>
        ) : null}
      </div>

      {!lead.canSpend ? (
        <p className="text-sm text-muted-foreground">Demo accounts can read results only.</p>
      ) : null}

      {searchNote ? <p className="text-sm text-muted-foreground">{searchNote}</p> : null}

      {!named && rows.length ? (
        <div className="flex flex-wrap items-center gap-3">
          <p className="text-sm">No named person yet</p>
          {lead.canSpend ? (
            <Button type="button" disabled={lead.busy} onClick={lead.findContacts}>
              {lead.busy ? "Working…" : "Find contacts"}
            </Button>
          ) : null}
        </div>
      ) : null}

      {rows.length ? (
        <ul className="space-y-2">
          {rows.map((contact) => (
            <ContactPerson key={contact.id} contact={contact} />
          ))}
        </ul>
      ) : (
        <Card>
          <CardHeader>
            <CardTitle>No contacts yet</CardTitle>
          </CardHeader>
          <CardContent className="space-y-3">
            <p className="text-sm text-muted-foreground">
              No people are saved for this business. Find contacts to look up names, emails, and
              phones.
            </p>
            {lead.canSpend ? (
              <Button type="button" disabled={lead.busy} onClick={lead.findContacts}>
                {lead.busy ? "Working…" : "Find contacts"}
              </Button>
            ) : null}
          </CardContent>
        </Card>
      )}

      <ContactJakeCall
        lead={lead}
        opener={opener}
        pitchOpener={pitchOpener}
        businessPhone={businessPhone}
      />
    </div>
  );
}
