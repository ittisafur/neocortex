import { useCallback, useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Label } from "@/components/ui/label";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { api } from "@/lib/api";
import type { KnowledgeDocument, Job } from "@/lib/types";
import { PageHeader } from "@/features/knowledge/PageHeader";
import { ProfileSelect } from "@/features/knowledge/ProfileSelect";

function fileToBase64(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      const result = String(reader.result || "");
      const base64 = result.includes(",") ? result.split(",")[1]! : result;
      resolve(base64);
    };
    reader.onerror = () => reject(reader.error ?? new Error("Failed to read file"));
    reader.readAsDataURL(file);
  });
}

export function DocumentsPage() {
  const [params, setParams] = useSearchParams();
  const profileId = params.get("profile_id") ?? "";
  const [documents, setDocuments] = useState<KnowledgeDocument[]>([]);
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [jobId, setJobId] = useState<string | null>(null);
  const [job, setJob] = useState<Job | null>(null);

  const setProfileId = (id: string) => {
    const next = new URLSearchParams(params);
    if (id) next.set("profile_id", id);
    else next.delete("profile_id");
    setParams(next, { replace: true });
  };

  const load = useCallback(async () => {
    if (!profileId) {
      setDocuments([]);
      return;
    }
    const res = await api.get<{ ok: boolean; documents: KnowledgeDocument[] }>(
      `/api/profiles/${profileId}/documents`,
    );
    setDocuments(res.documents ?? []);
  }, [profileId]);

  useEffect(() => {
    void load().catch((err: unknown) =>
      setError(err instanceof Error ? err.message : "Failed to load documents"),
    );
  }, [load]);

  useEffect(() => {
    if (!jobId) return;
    const timer = setInterval(() => {
      void api
        .get<{ ok: boolean; job: Job }>(`/api/jobs/${jobId}`)
        .then((res) => {
          setJob(res.job);
          const status = (res.job.status || "").toLowerCase();
          if (status === "completed" || status === "failed") {
            void load();
          }
        })
        .catch(() => undefined);
    }, 1500);
    return () => clearInterval(timer);
  }, [jobId, load]);

  async function upload(event: React.FormEvent) {
    event.preventDefault();
    if (!profileId || !file) return;
    setBusy(true);
    setError(null);
    try {
      const content_base64 = await fileToBase64(file);
      const res = await api.post<{
        ok: boolean;
        document: KnowledgeDocument;
        job_id: string;
      }>(`/api/profiles/${profileId}/documents`, {
        filename: file.name,
        content_type: file.type || "application/octet-stream",
        content_base64,
      });
      setJobId(res.job_id);
      setFile(null);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Upload failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-8">
      <PageHeader
        title="Documents"
        subtitle="Upload PDF or text files for knowledge indexing (base64 JSON upload)."
      />

      <div className="reveal reveal-delay-1 grid gap-4 border border-line bg-panel p-5 md:grid-cols-2">
        <ProfileSelect value={profileId} onChange={setProfileId} />
        <form onSubmit={(e) => void upload(e)} className="space-y-3">
          <div className="space-y-1.5">
            <Label htmlFor="doc-file">File (PDF / txt)</Label>
            <input
              id="doc-file"
              type="file"
              accept=".pdf,.txt,application/pdf,text/plain"
              className="block w-full text-sm text-ink/70 file:mr-3 file:border file:border-line file:bg-panel file:px-3 file:py-1.5 file:text-sm"
              onChange={(e) => setFile(e.target.files?.[0] ?? null)}
            />
          </div>
          <Button
            type="submit"
            variant="accent"
            disabled={busy || !profileId || !file}
          >
            {busy ? "Uploading…" : "Upload & index"}
          </Button>
        </form>
        {error ? <p className="text-sm text-danger md:col-span-2">{error}</p> : null}
        {job ? (
          <p className="font-mono text-xs text-ink/50 md:col-span-2">
            Index job {job.id}: {job.status}
            {job.error ? ` — ${job.error}` : ""}
          </p>
        ) : null}
      </div>

      <div className="reveal reveal-delay-2 overflow-hidden border border-line bg-panel">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Filename</TableHead>
              <TableHead>Type</TableHead>
              <TableHead>Size</TableHead>
              <TableHead>Status</TableHead>
              <TableHead>Uploaded</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {!profileId ? (
              <TableRow>
                <TableCell colSpan={5} className="py-8 text-center text-ink/50">
                  Select a profile to view documents.
                </TableCell>
              </TableRow>
            ) : documents.length === 0 ? (
              <TableRow>
                <TableCell colSpan={5} className="py-8 text-center text-ink/50">
                  No documents yet.
                </TableCell>
              </TableRow>
            ) : (
              documents.map((doc) => (
                <TableRow key={doc.id}>
                  <TableCell className="font-medium">{doc.filename}</TableCell>
                  <TableCell className="font-mono text-xs text-ink/60">
                    {doc.content_type || "—"}
                  </TableCell>
                  <TableCell className="font-mono text-xs">
                    {doc.byte_size?.toLocaleString() ?? "—"} B
                  </TableCell>
                  <TableCell>
                    <Badge variant="outline">{doc.status || "—"}</Badge>
                  </TableCell>
                  <TableCell className="font-mono text-xs text-ink/50">
                    {doc.uploaded_at?.slice(0, 19) || "—"}
                  </TableCell>
                </TableRow>
              ))
            )}
          </TableBody>
        </Table>
      </div>
    </div>
  );
}
