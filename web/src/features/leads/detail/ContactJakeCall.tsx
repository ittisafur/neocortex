import { Link } from "react-router-dom";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import type { LeadDetail } from "@/features/leads/detail/useLeadDetail";
import { phoneFormButton, tapLink, wrapSelectTrigger } from "@/features/phone/wrap";

export function ContactJakeCall({
  lead,
  opener,
  pitchOpener,
  businessPhone,
}: {
  lead: LeadDetail;
  opener: string;
  pitchOpener?: string;
  businessPhone: string;
}) {
  const phone = businessPhone.trim();
  const profiles = lead.profiles ?? [];

  return (
    <section className="border border-border bg-card p-4" aria-labelledby="jake-heading">
      <h3 id="jake-heading" className="font-display text-lg font-semibold">
        Call with Jake
      </h3>
      <p className="mt-1 text-sm text-muted-foreground">
        Jake can call this business for you. This queues a real phone call.
      </p>

      <div className="mt-4 space-y-3">
        <div className="space-y-1.5">
          <Label htmlFor="jake-profile">Profile</Label>
          {profiles.length ? (
            <Select
              value={lead.profileId || undefined}
              onValueChange={lead.setProfileId}
              disabled={lead.busy || !lead.canSpend}
            >
              <SelectTrigger id="jake-profile" className={`${wrapSelectTrigger} max-w-sm`} aria-label="Profile for the call">
                <SelectValue placeholder="Pick a profile" />
              </SelectTrigger>
              <SelectContent>
                {profiles.map((profile) => (
                  <SelectItem key={profile.id} value={profile.id}>
                    {profile.name}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          ) : (
            <p className="text-sm text-muted-foreground">No profile is available for the call.</p>
          )}
        </div>

        <div>
          <p className="text-sm text-muted-foreground">What Jake will open with</p>
          <p className="mt-1 whitespace-pre-wrap break-words text-sm">
            {opener.trim() || "No opener yet. Jake will call without a prepared first line."}
          </p>
          {!opener.trim() && (pitchOpener || "").trim() ? (
            <p className="mt-2 whitespace-pre-wrap break-words text-sm text-muted-foreground">
              The pitch opener is ready, but this call uses the older note, which has no opener.
            </p>
          ) : null}
        </div>

        {!phone ? (
          <p className="text-sm text-warn">This lead has no business phone, so Jake cannot place the call.</p>
        ) : null}

        {lead.canSpend ? (
          <Button
            type="button"
            variant="outline"
            className={phoneFormButton}
            disabled={lead.busy || !lead.profileId || !phone}
            onClick={lead.callWithJake}
          >
            {lead.busy ? "Working…" : "Call with Jake"}
          </Button>
        ) : (
          <p className="text-sm text-muted-foreground">Demo accounts can read results only.</p>
        )}

        {lead.queuedForVoice ? (
          <p className="text-sm text-ok">
            Queued for a call.{" "}
            <Link to="/voice/queue" className={`${tapLink} underline decoration-border underline-offset-2`}>
              Open the voice queue
            </Link>
          </p>
        ) : null}
      </div>
    </section>
  );
}
