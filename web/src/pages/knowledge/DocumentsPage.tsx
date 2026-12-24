import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Fragment, useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Card, CardContent } from "@/components/ui/card";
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
import { DemoUnavailable } from "@/components/DemoUnavailable";
import { EmptyRecord, PhoneOnly, RecordCard } from "@/features/phone/RecordCards";
import { useIsPhone } from "@/lib/useIsPhone";
import { phoneFormButton, wrapText } from "@/features/phone/wrap";
import { api } from "@/lib/api";
import { useIsDemo } from "@/lib/useCurrentUser";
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

function documentStatusLabel(status: string | undefined): string {
  const raw = (status || "").trim().toLowerCase();
  if (!raw) return "Unknown";
  if (raw === "indexed" || raw === "ready" || raw === "completed" || raw === "processed") {
    return "Ready";
  }
  if (raw === "pending" || raw === "queued" || raw === "processing" || raw === "indexing") {
    return "Indexing";
  }
  if (raw === "failed" || raw === "error") return "Could not index";
  return status || "Unknown";
}

function jobStatusLabel(job: Job): string {
  const status = (job.status || "").toLowerCase();
  if (status === "completed") return "File indexed.";
  if (status === "failed") {
    return job.error ? `Could not index this file. ${job.error}` : "Could not index this file.";
  }
  return "Indexing your file…";
}

type EditDraft = {
  documentId: string;
  originalProfileId: string;
  filename: string;
  profileId: string;
  replaceFile: File | null;
};

export function DocumentsPage() {
  const qc = useQueryClient();
  const isDemo = useIsDemo();
  const isPhone = useIsPhone();
  const [params, setParams] = useSearchParams();
  const profileId = params.get("profile_id") ?? "";
  const [file, setFile] = useState<File | null>(null);
  const [jobId, setJobId] = useState<string | null>(null);
  const [editDraft, setEditDraft] = useState<EditDraft | null>(null);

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

  const patchDocument = useMutation({
    mutationFn: async (draft: EditDraft) => {
      const body: Record<string, unknown> = {
        filename: draft.filename.trim(),
        profile_id: draft.profileId,
      };
      if (draft.replaceFile) {
        body.content_base64 = await fileToBase64(draft.replaceFile);
        body.content_type = draft.replaceFile.type || "application/octet-stream";
      } else {
        body.reindex = true;
      }
      return api<{ ok: boolean; document: KnowledgeDocument; job_id?: string }>(
        `/api/documents/${draft.documentId}`,
        { method: "PATCH", body },
      );
    },
    onSuccess: (res, draft) => {
      if (res.job_id) setJobId(res.job_id);
      setEditDraft(null);
      void qc.invalidateQueries({ queryKey: ["documents", draft.originalProfileId] });
      void qc.invalidateQueries({ queryKey: ["documents", draft.profileId] });
      if (profileId) void qc.invalidateQueries({ queryKey: ["documents", profileId] });
    },
  });

  const documents = documentsQuery.data ?? [];

  function handleUpload(event: React.FormEvent) {
    event.preventDefault();
    if (isDemo || !profileId || !file) return;
    upload.mutate(file);
  }

  function startEdit(doc: KnowledgeDocument) {
    setEditDraft({
      documentId: doc.id,
      originalProfileId: doc.profile_id,
      filename: doc.filename,
      profileId: doc.profile_id,
      replaceFile: null,
    });
  }

  function handleSaveEdit(event: React.FormEvent) {
    event.preventDefault();
    if (isDemo || !editDraft || !editDraft.filename.trim() || !editDraft.profileId) return;
    patchDocument.mutate(editDraft);
  }

  const tableColSpan = 6;

  function statusBadge(doc: KnowledgeDocument) {
    const label = documentStatusLabel(doc.status);
    return (
      <Badge variant={label === "Ready" ? "ok" : label === "Could not index" ? "danger" : "outline"}>
        {label}
      </Badge>
    );
  }

  function editForm(doc: KnowledgeDocument) {
    if (!editDraft || editDraft.documentId !== doc.id) return null;
    return (
      <form onSubmit={handleSaveEdit} className="grid gap-4 md:grid-cols-2">
        <div className="space-y-1.5">
          <Label htmlFor={`edit-filename-${doc.id}`}>Filename</Label>
          <Input
            id={`edit-filename-${doc.id}`}
            value={editDraft.filename}
            onChange={(e) => setEditDraft({ ...editDraft, filename: e.target.value })}
            required
          />
        </div>
        <ProfileSelect
          id={`edit-profile-${doc.id}`}
          value={editDraft.profileId}
          onChange={(id) => setEditDraft({ ...editDraft, profileId: id })}
        />
        <div className="space-y-1.5 md:col-span-2">
          <Label htmlFor={`edit-file-${doc.id}`}>Replace file (optional)</Label>
          <Input
            id={`edit-file-${doc.id}`}
            type="file"
            accept=".pdf,.txt,application/pdf,text/plain"
            onChange={(e) =>
              setEditDraft({
                ...editDraft,
                replaceFile: e.target.files?.[0] ?? null,
              })
            }
          />
        </div>
        <div className="flex flex-col gap-2 sm:flex-row sm:flex-wrap md:col-span-2">
          <Button
            type="submit"
            variant="accent"
            className={phoneFormButton}
            disabled={
              patchDocument.isPending || !editDraft.filename.trim() || !editDraft.profileId
            }
          >
            {patchDocument.isPending ? "Saving…" : "Save and re-index"}
          </Button>
          <Button
            type="button"
            variant="outline"
            className={phoneFormButton}
            disabled={patchDocument.isPending}
            onClick={() => setEditDraft(null)}
          >
            Cancel
          </Button>
        </div>
      </form>
    );
  }

  return (
    <div className="space-y-8">
      <PageHeader
        title="Documents"
        subtitle="Upload PDFs or text files so search and calls can use your company information."
      />

      <Card className="reveal reveal-delay-1">
        <CardContent className="grid gap-4 md:grid-cols-2">
          <ProfileSelect id="documents-profile" value={profileId} onChange={setProfileId} />
          {isDemo ? (
            <DemoUnavailable />
          ) : (
            <form onSubmit={handleUpload} className="space-y-3">
              <div className="space-y-1.5">
                <Label htmlFor="doc-file">File (PDF or text)</Label>
                <Input
                  id="doc-file"
                  type="file"
                  accept=".pdf,.txt,application/pdf,text/plain"
                  onChange={(e) => setFile(e.target.files?.[0] ?? null)}
                />
              </div>
              <Button
                type="submit"
                variant="accent"
                className={phoneFormButton}
                disabled={upload.isPending || !profileId || !file}
              >
                {upload.isPending ? "Uploading…" : "Upload"}
              </Button>
            </form>
          )}
          {upload.isError ? (
            <p className="text-sm text-destructive md:col-span-2">{errMessage(upload.error)}</p>
          ) : null}
          {documentsQuery.isError && profileId ? (
            <p className="text-sm text-destructive md:col-span-2">
              {errMessage(documentsQuery.error)}
            </p>
          ) : null}
          {patchDocument.isError ? (
            <p className="text-sm text-destructive md:col-span-2">
              {errMessage(patchDocument.error)}
            </p>
          ) : null}
          {job ? (
            <p className="text-sm text-muted-foreground md:col-span-2">{jobStatusLabel(job)}</p>
          ) : null}
        </CardContent>
      </Card>

      {profileId && documentsQuery.isPending ? (
        <ListSkeleton rows={5} className="reveal reveal-delay-2" />
      ) : isPhone ? (
        <PhoneOnly className="reveal reveal-delay-2">
          {!profileId ? (
            <EmptyRecord>Choose a profile to view documents.</EmptyRecord>
          ) : documents.length === 0 ? (
            <EmptyRecord>No documents yet. Upload a PDF or text file above.</EmptyRecord>
          ) : (
            documents.map((doc) => (
              <div key={doc.id} className="space-y-3">
                <RecordCard
                  title={doc.filename}
                  fields={[
                    { label: "Type", value: doc.content_type || "—" },
                    { label: "Size", value: `${doc.byte_size?.toLocaleString() ?? "—"} B` },
                    { label: "Status", value: statusBadge(doc) },
                    { label: "Uploaded", value: doc.uploaded_at?.slice(0, 19) || "—" },
                  ]}
                  actions={
                    isDemo ? (
                      <span className="text-xs text-muted-foreground">Not available in demo accounts</span>
                    ) : (
                      <Button
                        type="button"
                        variant="outline"
                        disabled={Boolean(editDraft && editDraft.documentId !== doc.id)}
                        onClick={() => startEdit(doc)}
                      >
                        Edit
                      </Button>
                    )
                  }
                />
                {editDraft?.documentId === doc.id ? (
                  <Card>
                    <CardContent className="bg-muted/40 p-4">{editForm(doc)}</CardContent>
                  </Card>
                ) : null}
              </div>
            ))
          )}
        </PhoneOnly>
      ) : (
        <Card className="reveal reveal-delay-2 overflow-hidden">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Filename</TableHead>
                <TableHead>Type</TableHead>
                <TableHead>Size</TableHead>
                <TableHead>Status</TableHead>
                <TableHead>Uploaded</TableHead>
                <TableHead className="w-[100px]">Actions</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {!profileId ? (
                <TableRow>
                  <TableCell colSpan={tableColSpan} className="py-8 text-center text-muted-foreground">
                    Choose a profile to view documents.
                  </TableCell>
                </TableRow>
              ) : documents.length === 0 ? (
                <TableRow>
                  <TableCell colSpan={tableColSpan} className="py-8 text-center text-muted-foreground">
                    No documents yet. Upload a PDF or text file above.
                  </TableCell>
                </TableRow>
              ) : (
                documents.map((doc) => (
                  <Fragment key={doc.id}>
                    <TableRow>
                      <TableCell className={`font-medium ${wrapText}`}>{doc.filename}</TableCell>
                      <TableCell className={`font-mono text-xs text-muted-foreground ${wrapText}`}>
                        {doc.content_type || "—"}
                      </TableCell>
                      <TableCell className="font-mono text-xs">
                        {doc.byte_size?.toLocaleString() ?? "—"} B
                      </TableCell>
                      <TableCell>{statusBadge(doc)}</TableCell>
                      <TableCell className="font-mono text-xs text-muted-foreground">
                        {doc.uploaded_at?.slice(0, 19) || "—"}
                      </TableCell>
                      <TableCell>
                        {isDemo ? (
                          <span className="text-xs text-muted-foreground">Not available in demo accounts</span>
                        ) : (
                          <Button
                            type="button"
                            variant="outline"
                            size="sm"
                            disabled={Boolean(editDraft && editDraft.documentId !== doc.id)}
                            onClick={() => startEdit(doc)}
                          >
                            Edit
                          </Button>
                        )}
                      </TableCell>
                    </TableRow>
                    {editDraft?.documentId === doc.id ? (
                      <TableRow key={`${doc.id}-edit`}>
                        <TableCell colSpan={tableColSpan} className="bg-muted/40 p-4">
                          {editForm(doc)}
                        </TableCell>
                      </TableRow>
                    ) : null}
                  </Fragment>
                ))
              )}
            </TableBody>
          </Table>
        </Card>
      )}
    </div>
  );
}
