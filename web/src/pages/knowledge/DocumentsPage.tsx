import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Label } from "@/components/ui/label";
import { ListSkeleton } from "@/components/ui/skeleton";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { errMessage } from "@/features/voice/err";
import { PageHeader } from "@/features/knowledge/PageHeader";
import { ProfileSelect } from "@/features/knowledge/ProfileSelect";
import { api } from "@/lib/api";
import type { KnowledgeDocument, Job } from "@/lib/types";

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
  const qc = useQueryClient();
  const [params, setParams] = useSearchParams();
  const profileId = params.get("profile_id") ?? "";
  const [file, setFile] = useState<File | null>(null);
  const [jobId, setJobId] = useState<string | null>(null);

  const setProfileId = (id: string) => {
    const next = new URLSearchParams(params);
    if (id) next.set("profile_id", id);
    else next.delete("profile_id");
    setParams(next, { replace: true });
  };

  const documentsQuery = useQuery({
    queryKey: ["documents", profileId],
    queryFn: async () => {
      const res = await api.get<{ ok: boolean; documents: KnowledgeDocument[] }>(
        `/api/profiles/${profileId}/documents`,
      );
      return res.documents ?? [];
    },
    enabled: Boolean(profileId),
  });

  const jobQuery = useQuery({
    queryKey: ["jobs", jobId],
    queryFn: async () => {
      const res = await api.get<{ ok: boolean; job: Job }>(`/api/jobs/${jobId!}`);
      return res.job;
    },
    enabled: Boolean(jobId),
    refetchInterval: (query) => {
      const status = (query.state.data?.status || "").toLowerCase();
      if (status === "completed" || status === "failed") return false;
      return 1500;
    },
  });

  const job = jobQuery.data ?? null;

  useEffect(() => {
    if (!job) return;
    const status = (job.status || "").toLowerCase();
    if (status === "completed" || status === "failed") {
      void qc.invalidateQueries({ queryKey: ["documents", profileId] });
    }
  }, [job, profileId, qc]);

  const upload = useMutation({
    mutationFn: async (uploadFile: File) => {
      const content_base64 = await fileToBase64(uploadFile);
      return api.post<{
        ok: boolean;
        document: KnowledgeDocument;
        job_id: string;
      }>(`/api/profiles/${profileId}/documents`, {
        filename: uploadFile.name,
        content_type: uploadFile.type || "application/octet-stream",
        content_base64,
      });
    },
    onSuccess: (res) => {
      setJobId(res.job_id);
      setFile(null);
      void qc.invalidateQueries({ queryKey: ["documents", profileId] });
    },
  });

  const documents = documentsQuery.data ?? [];

  function handleUpload(event: React.FormEvent) {
    event.preventDefault();
    if (!profileId || !file) return;
    upload.mutate(file);
  }

  return (
    <div className="space-y-8">
      <PageHeader
        title="Documents"
        subtitle="Upload PDF or text files for knowledge indexing (base64 JSON upload)."
      />

      <div className="reveal reveal-delay-1 grid gap-4 border border-line bg-panel p-5 md:grid-cols-2">
        <ProfileSelect value={profileId} onChange={setProfileId} />
        <form onSubmit={handleUpload} className="space-y-3">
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
            disabled={upload.isPending || !profileId || !file}
          >
            {upload.isPending ? "Uploading…" : "Upload & index"}
          </Button>
        </form>
        {upload.isError ? (
          <p className="text-sm text-danger md:col-span-2">{errMessage(upload.error)}</p>
        ) : null}
        {documentsQuery.isError && profileId ? (
          <p className="text-sm text-danger md:col-span-2">
            {errMessage(documentsQuery.error)}
          </p>
        ) : null}
        {job ? (
          <p className="font-mono text-xs text-ink/50 md:col-span-2">
            Index job {job.id}: {job.status}
            {job.error ? ` — ${job.error}` : ""}
          </p>
        ) : null}
      </div>

      {profileId && documentsQuery.isPending ? (
        <ListSkeleton rows={5} className="reveal reveal-delay-2" />
      ) : (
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
      )}
    </div>
  );
}
