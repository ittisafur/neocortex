import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { api } from "@/lib/api";
import { PageHeader } from "@/features/knowledge/PageHeader";
import { ProfileSelect } from "@/features/knowledge/ProfileSelect";

const NO_COMPANY_INFO = "NO_COMPANY_INFO";

type SearchHit = {
  document_id?: string;
  chunk_id?: string;
  score?: number;
  text?: string;
  filename?: string;
};

type SearchResponse = {
  ok: boolean;
  /** Backend joins chunks with `\n\n`; may also arrive as string[]. */
  snippets: string | string[];
  hits: SearchHit[];
};

/** Normalize API snippets into displayable chunks; treat sentinel as empty. */
function normalizeSnippets(raw: string | string[] | null | undefined): string[] {
  if (raw == null) return [];
  if (typeof raw === "string") {
    const trimmed = raw.trim();
    if (!trimmed || trimmed === NO_COMPANY_INFO) return [];
    return trimmed
      .split(/\n\n+/)
      .map((s) => s.trim())
      .filter(Boolean);
  }
  if (Array.isArray(raw)) {
    return raw
      .filter((s): s is string => typeof s === "string")
      .map((s) => s.trim())
      .filter((s) => s.length > 0 && s !== NO_COMPANY_INFO);
  }
  return [];
}

export function SearchPage() {
  const [profileId, setProfileId] = useState("");
  const [question, setQuestion] = useState("");
  const [topK, setTopK] = useState(5);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [snippets, setSnippets] = useState<string[]>([]);
  const [hits, setHits] = useState<SearchHit[]>([]);
  const [searched, setSearched] = useState(false);

  async function runSearch(event: React.FormEvent) {
    event.preventDefault();
    if (!profileId || !question.trim()) return;
    setBusy(true);
    setError(null);
    try {
      const res = await api.post<SearchResponse>("/api/knowledge/search", {
        profile_id: profileId,
        question: question.trim(),
        top_k: topK,
      });
      setSnippets(normalizeSnippets(res.snippets));
      setHits(Array.isArray(res.hits) ? res.hits : []);
      setSearched(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Search failed");
      setSnippets([]);
      setHits([]);
      setSearched(false);
    } finally {
      setBusy(false);
    }
  }

  const hasResults = snippets.length > 0 || hits.length > 0;

  return (
    <div className="space-y-8">
      <PageHeader
        title="Knowledge search"
        subtitle="Semantic search over indexed company documents."
      />

      <form
        onSubmit={(e) => void runSearch(e)}
        className="reveal reveal-delay-1 grid gap-4 border border-line bg-panel p-5 md:grid-cols-2"
      >
        <ProfileSelect value={profileId} onChange={setProfileId} />
        <div className="space-y-1.5">
          <Label htmlFor="top-k">Top K</Label>
          <Input
            id="top-k"
            type="number"
            min={1}
            max={20}
            value={topK}
            onChange={(e) => setTopK(Number(e.target.value) || 5)}
          />
        </div>
        <div className="space-y-1.5 md:col-span-2">
          <Label htmlFor="question">Question</Label>
          <Input
            id="question"
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            placeholder="What are our service areas?"
            required
          />
        </div>
        <div className="flex justify-end md:col-span-2">
          <Button
            type="submit"
            variant="accent"
            disabled={busy || !profileId || !question.trim()}
          >
            {busy ? "Searching…" : "Search"}
          </Button>
        </div>
        {error ? <p className="text-sm text-danger md:col-span-2">{error}</p> : null}
      </form>

      <div className="reveal reveal-delay-2 space-y-4">
        {snippets.length > 0 ? (
          <div className="border border-line bg-panel p-5">
            <h3 className="font-display text-lg font-semibold text-ink">Snippets</h3>
            <ul className="mt-3 space-y-3">
              {snippets.map((snippet, i) => (
                <li key={i} className="border-l-2 border-accent/40 pl-3 text-sm text-ink/80 whitespace-pre-wrap">
                  {snippet}
                </li>
              ))}
            </ul>
          </div>
        ) : null}

        {hits.length > 0 ? (
          <div className="border border-line bg-panel p-5">
            <h3 className="font-display text-lg font-semibold text-ink">Hits</h3>
            <ul className="mt-3 space-y-3">
              {hits.map((hit, i) => (
                <li key={hit.chunk_id || i} className="text-sm">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-medium text-ink">
                      {hit.filename || hit.document_id || `Hit ${i + 1}`}
                    </span>
                    {typeof hit.score === "number" ? (
                      <span className="font-mono text-xs text-ink/40">
                        score {hit.score.toFixed(3)}
                      </span>
                    ) : null}
                  </div>
                  {hit.text ? (
                    <p className="mt-1 text-ink/70 line-clamp-4">{hit.text}</p>
                  ) : null}
                </li>
              ))}
            </ul>
          </div>
        ) : null}

        {!busy && !error && !hasResults ? (
          <p className="text-sm text-ink/50">
            {searched
              ? "No company info found for this question."
              : "Run a search to see results."}
          </p>
        ) : null}
      </div>
    </div>
  );
}
