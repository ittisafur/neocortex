import { Linkedin, Mail, Phone } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { outsideHref } from "@/features/leads/detail/LeadBits";
import type { ContactDto } from "@/features/leads/types";
import { tapLink, wrapText } from "@/features/phone/wrap";

export type ContactRow = ContactDto & {
  email_status?: string;
  stale?: number | boolean;
};

export type ShownContact = {
  id: string;
  title: string;
  role: string;
  email: string;
  phone: string;
  linkedin: string;
  emailStatus?: string | null;
  main: boolean;
  stale: boolean;
  named: boolean;
};

export function isMainContact(contact: ContactRow): boolean {
  return contact.is_primary === true || contact.is_primary === 1;
}

export function sortContacts(contacts: ContactRow[]): ContactRow[] {
  return [...contacts].sort((a, b) => {
    const staleA = a.stale === true || a.stale === 1 ? 1 : 0;
    const staleB = b.stale === true || b.stale === 1 ? 1 : 0;
    if (staleA !== staleB) return staleA - staleB;
    return Number(isMainContact(b)) - Number(isMainContact(a));
  });
}

export function emailCheckWords(status?: string | null): string | null {
  const value = (status || "").trim().toLowerCase();
  if (!value) return null;
  if (value === "valid") return "Checked, this email looks real";
  if (value === "invalid") return "Checked, this email looks wrong";
  if (value === "catch_all") return "Checked, this domain accepts any address";
  if (value === "unknown_provider") return "Could not check this email";
  if (value === "unknown") return "Not checked yet";
  return null;
}

function telHref(phone: string): string {
  const trimmed = phone.trim();
  const digits = trimmed.replace(/[^\d+]/g, "");
  return `tel:${digits || trimmed}`;
}

function linkedinHref(url: string): string {
  const href = outsideHref(url);
  if (!href) return "";
  try {
    const host = new URL(href).hostname.toLowerCase();
    if (host === "linkedin.com" || host.endsWith(".linkedin.com")) return href;
  } catch {
    return "";
  }
  return "";
}

export function phoneKey(phone: string): string {
  return phone.replace(/\D/g, "");
}

export function emailKey(email: string): string {
  return email.trim().toLowerCase();
}

export function unnamedContactTitle(contact: {
  title?: string | null;
  email?: string | null;
  phone?: string | null;
  linkedin_url?: string | null;
}): string {
  const role = (contact.title || "").trim().toLowerCase();
  const email = (contact.email || "").trim();
  const phone = (contact.phone || "").trim();
  if (role === "website contact" || role === "website email") return "Website email";
  if (role === "business phone") return "Business phone";
  if (email && !phone) return "Website email";
  if (phone && !email) return "Business phone";
  if (email) return "Website email";
  if (phone) return "Business phone";
  if ((contact.linkedin_url || "").trim()) return "LinkedIn profile";
  return "Contact";
}

export function shownContacts(contacts: ContactRow[], businessPhone: string): ShownContact[] {
  const seenEmails = new Set<string>();
  const seenPhones = new Set<string>();
  const rows: ShownContact[] = [];

  for (const contact of sortContacts(contacts)) {
    const name = (contact.full_name || "").trim();
    const emailRaw = (contact.email || "").trim();
    const phoneRaw = (contact.phone || "").trim();
    const linkedinRaw = (contact.linkedin_url || "").trim();
    const email = emailRaw && !seenEmails.has(emailKey(emailRaw)) ? emailRaw : "";
    const phone = phoneRaw && !seenPhones.has(phoneKey(phoneRaw)) ? phoneRaw : "";
    const linkedin = linkedinHref(linkedinRaw);
    if (email) seenEmails.add(emailKey(email));
    if (phone) seenPhones.add(phoneKey(phone));
    if (!name && !email && !phone && !linkedin) continue;

    const named = Boolean(name);
    const role = (contact.title || "").trim();
    rows.push({
      id: contact.id,
      title: named ? name : unnamedContactTitle(contact),
      role: named && role && role.toLowerCase() !== "website contact" ? role : "",
      email,
      phone,
      linkedin,
      emailStatus: email ? contact.email_status : null,
      main: isMainContact(contact),
      stale: contact.stale === true || contact.stale === 1,
      named,
    });
  }

  const shopPhone = businessPhone.trim();
  if (shopPhone && !seenPhones.has(phoneKey(shopPhone))) {
    rows.push({
      id: "business-phone",
      title: "Business phone",
      role: "",
      email: "",
      phone: shopPhone,
      linkedin: "",
      main: false,
      stale: false,
      named: false,
    });
  }

  return rows;
}

export function ContactPerson({ contact }: { contact: ShownContact }) {
  const check = contact.email ? emailCheckWords(contact.emailStatus) : null;

  return (
    <li className="border border-border bg-card px-3 py-2.5">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className={`font-display text-sm font-semibold ${wrapText}`}>{contact.title}</h3>
            {contact.main ? (
              <Badge variant="accent" className="normal-case tracking-normal">
                Main contact
              </Badge>
            ) : null}
            {contact.stale ? (
              <Badge variant="warn" className="normal-case tracking-normal">
                May be out of date
              </Badge>
            ) : null}
          </div>
          {contact.role ? (
            <p className="mt-0.5 text-sm text-muted-foreground">{contact.role}</p>
          ) : null}
          {check ? (
            <p
              className={
                (contact.emailStatus || "").toLowerCase() === "invalid"
                  ? "mt-0.5 text-xs text-destructive"
                  : (contact.emailStatus || "").toLowerCase() === "valid"
                    ? "mt-0.5 text-xs text-ok"
                    : "mt-0.5 text-xs text-muted-foreground"
              }
            >
              {check}
            </p>
          ) : null}
        </div>
        <div className="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1 text-sm">
          {contact.email ? (
            <a
              href={`mailto:${contact.email}`}
              aria-label={`Email ${contact.title}: ${contact.email}`}
              className={`${tapLink} max-w-full gap-1 break-all underline decoration-border underline-offset-2 hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/40`}
            >
              <Mail className="size-3.5 shrink-0" aria-hidden="true" />
              {contact.email}
            </a>
          ) : null}
          {contact.phone ? (
            <a
              href={telHref(contact.phone)}
              aria-label={`Call ${contact.title}: ${contact.phone}`}
              className={`${tapLink} gap-1 underline decoration-border underline-offset-2 hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/40`}
            >
              <Phone className="size-3.5 shrink-0" aria-hidden="true" />
              {contact.phone}
            </a>
          ) : null}
          {contact.linkedin ? (
            <a
              href={contact.linkedin}
              target="_blank"
              rel="noreferrer"
              aria-label={`Open LinkedIn for ${contact.title}`}
              className={`${tapLink} gap-1 underline decoration-border underline-offset-2 hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/40`}
            >
              <Linkedin className="size-3.5 shrink-0" aria-hidden="true" />
              LinkedIn
            </a>
          ) : null}
        </div>
      </div>
    </li>
  );
}
