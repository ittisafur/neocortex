import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Fragment, useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Input } from "@/components/ui/input";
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
import { DemoUnavailable } from "@/components/DemoUnavailable";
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

  return (
    <div className="space-y-8">
      <PageHeader
        title="Documents"
        subtitle="Upload PDF or text files for knowledge indexing (base64 JSON upload)."
      />

      <div className="reveal reveal-delay-1 grid gap-4 border border-line bg-panel p-5 md:grid-cols-2">
        <ProfileSelect value={profileId} onChange={setProfileId} />
        {isDemo ? (
          <DemoUnavailable />
        ) : (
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
        )}
        {upload.isError ? (
          <p className="text-sm text-danger md:col-span-2">{errMessage(upload.error)}</p>
        ) : null}
        {documentsQuery.isError && profileId ? (
          <p className="text-sm text-danger md:col-span-2">
            {errMessage(documentsQuery.error)}
          </p>
        ) : null}
        {patchDocument.isError ? (
          <p className="text-sm text-danger md:col-span-2">
            {errMessage(patchDocument.error)}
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
                <TableHead className="w-[100px]">Actions</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {!profileId ? (
                <TableRow>
                  <TableCell colSpan={tableColSpan} className="py-8 text-center text-ink/50">
                    Select a profile to view documents.
                  </TableCell>
                </TableRow>
              ) : documents.length === 0 ? (
                <TableRow>
                  <TableCell colSpan={tableColSpan} className="py-8 text-center text-ink/50">
                    No documents yet.
                  </TableCell>
                </TableRow>
              ) : (
                documents.map((doc) => (
                  <Fragment key={doc.id}>
                    <TableRow>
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
                      <TableCell>
                        {isDemo ? (
                          <span className="text-xs text-ink/50">Not available in demo accounts</span>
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
                        <TableCell colSpan={tableColSpan} className="bg-panel/80 p-4">
                          <form onSubmit={handleSaveEdit} className="grid gap-4 md:grid-cols-2">
                            <div className="space-y-1.5">
                              <Label htmlFor={`edit-filename-${doc.id}`}>Filename</Label>
                              <Input
                                id={`edit-filename-${doc.id}`}
                                value={editDraft.filename}
                                onChange={(e) =>
                                  setEditDraft({ ...editDraft, filename: e.target.value })
                                }
                                required
                              />
                            </div>
                            <ProfileSelect
                              value={editDraft.profileId}
                              onChange={(id) =>
                                setEditDraft({ ...editDraft, profileId: id })
                              }
                            />
                            <div className="space-y-1.5 md:col-span-2">
                              <Label htmlFor={`edit-file-${doc.id}`}>
                                Replace file (optional)
                              </Label>
                              <input
                                id={`edit-file-${doc.id}`}
                                type="file"
                                accept=".pdf,.txt,application/pdf,text/plain"
                                className="block w-full text-sm text-ink/70 file:mr-3 file:border file:border-line file:bg-panel file:px-3 file:py-1.5 file:text-sm"
                                onChange={(e) =>
                                  setEditDraft({
                                    ...editDraft,
                                    replaceFile: e.target.files?.[0] ?? null,
                                  })
                                }
                              />
                            </div>
                            <div className="flex flex-wrap gap-2 md:col-span-2">
                              <Button
                                type="submit"
                                variant="accent"
                                disabled={
                                  patchDocument.isPending ||
                                  !editDraft.filename.trim() ||
                                  !editDraft.profileId
                                }
                              >
                                {patchDocument.isPending ? "Saving…" : "Save & re-index"}
                              </Button>
                              <Button
                                type="button"
                                variant="outline"
                                disabled={patchDocument.isPending}
                                onClick={() => setEditDraft(null)}
                              >
                                Cancel
                              </Button>
                            </div>
                          </form>
                        </TableCell>
                      </TableRow>
                    ) : null}
                  </Fragment>
                ))
              )}
            </TableBody>
          </Table>
        </div>
      )}
    </div>
  );
}
