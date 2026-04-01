import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useNavigate } from "react-router-dom";

import { getJson, postJson } from "../lib/api";
import { usePersistedJobId } from "../hooks/usePersistedJobId";
import type { KindleCategory, KindleCategoryHistory } from "../lib/types";
import BookSearchBar from "../components/BookSearchBar";
import CheckboxField from "../components/CheckboxField";
import JobConsole from "../components/JobConsole";
import Breadcrumb from "../components/Breadcrumb";
import PageHeader from "../components/PageHeader";

const CATEGORY_OPTIONS = [
  "Fantasy/Romance",
  "Contemporary Romance",
  "Historical Romance",
  "Historical Fiction",
  "Science Fiction",
  "Fantasy",
  "Thriller/Mystery",
  "Horror",
  "Literary Fiction",
  "Food/Cooking",
  "Home/Organization",
  "Gaming",
  "Drama",
  "Other",
];

export default function KindleDiscovery() {
  const navigate = useNavigate();
  const [categories, setCategories] = useState<KindleCategory[]>([]);
  const [categorySelection, setCategorySelection] = useState<number[]>([]);
  const [categorySearch, setCategorySearch] = useState("");
  const [trackedSearch, setTrackedSearch] = useState("");
  const [groupFilter, setGroupFilter] = useState("All");
  const [selectedAvailable, setSelectedAvailable] = useState<number[]>([]);
  const [selectedTracked, setSelectedTracked] = useState<number[]>([]);
  const [categoryHistory, setCategoryHistory] = useState<KindleCategoryHistory[]>([]);
  const [jobId, setJobId] = usePersistedJobId("kindle-discovery");
  const [refreshKey, setRefreshKey] = useState(0);
  const [newTitle, setNewTitle] = useState("");
  const [newCategory, setNewCategory] = useState(CATEGORY_OPTIONS[0]);
  const [error, setError] = useState<string | null>(null);

  const handleJobDone = useCallback(() => {
    setJobId(null);
    setRefreshKey((k) => k + 1);
  }, [setJobId]);

  useEffect(() => {
    getJson<{ items: KindleCategory[] }>("/api/kindle/categories").then((resp) => {
      setCategories(resp.items);
      setCategorySelection(resp.items.filter((c) => c.tracked).map((c) => c.id));
    }).catch((e) => setError(e instanceof Error ? e.message : "Failed to load categories"));
    getJson<{ items: KindleCategoryHistory[] }>("/api/kindle/categories/history")
      .then((resp) => setCategoryHistory(resp.items))
      .catch((e) => setError(e instanceof Error ? e.message : "Failed to load category history"));
  }, [refreshKey]);

  const trackedIds = new Set(categories.filter((c) => c.tracked).map((c) => c.id));

  const needsWarmup = categoryHistory.filter((c) => Number(c.days_with_data ?? 0) < 30);

  const groupOptions = useMemo(() => {
    const groups = new Set<string>();
    categories.forEach((cat) => {
      const path = cat.category_path || cat.parent_path || "Other";
      const group = path.split(" > ")[0].split(" / ")[0].trim() || "Other";
      groups.add(group);
    });
    return ["All", ...Array.from(groups).sort()];
  }, [categories]);

  const availableCategories = useMemo(() => {
    const term = categorySearch.trim().toLowerCase();
    return categories.filter((cat) => {
      if (categorySelection.includes(cat.id)) return false;
      if (groupFilter !== "All") {
        const path = cat.category_path || cat.parent_path || "Other";
        const group = path.split(" > ")[0].split(" / ")[0].trim() || "Other";
        if (group !== groupFilter) return false;
      }
      if (!term) return true;
      const haystack = `${cat.category_name} ${cat.category_path ?? ""} ${cat.parent_path ?? ""}`.toLowerCase();
      return haystack.includes(term);
    });
  }, [categories, categorySelection, categorySearch, groupFilter]);

  const trackedCategories = useMemo(() => {
    const term = trackedSearch.trim().toLowerCase();
    return categories.filter((cat) => {
      if (!categorySelection.includes(cat.id)) return false;
      if (!term) return true;
      const haystack = `${cat.category_name} ${cat.category_path ?? ""} ${cat.parent_path ?? ""}`.toLowerCase();
      return haystack.includes(term);
    });
  }, [categories, categorySelection, trackedSearch]);

  const handleSaveCategories = async () => {
    try {
      setError(null);
      const toTrack = categorySelection.filter((id) => !trackedIds.has(id));
      const toUntrack = Array.from(trackedIds).filter((id) => !categorySelection.includes(id));
      await postJson("/api/kindle/categories/set-tracked", { track_ids: toTrack, untrack_ids: toUntrack });
      const refreshed = await getJson<{ items: KindleCategory[] }>("/api/kindle/categories");
      setCategories(refreshed.items);
      setCategorySelection(refreshed.items.filter((c) => c.tracked).map((c) => c.id));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save categories");
    }
  };

  const addSelected = () => {
    if (!selectedAvailable.length) return;
    setCategorySelection((prev) => Array.from(new Set([...prev, ...selectedAvailable])));
    setSelectedAvailable([]);
  };

  const removeSelected = () => {
    if (!selectedTracked.length) return;
    setCategorySelection((prev) => prev.filter((id) => !selectedTracked.includes(id)));
    setSelectedTracked([]);
  };

  const addAllFiltered = () => {
    const ids = availableCategories.map((c) => c.id);
    setCategorySelection((prev) => Array.from(new Set([...prev, ...ids])));
  };

  const removeAllFiltered = () => {
    const ids = new Set(trackedCategories.map((c) => c.id));
    setCategorySelection((prev) => prev.filter((id) => !ids.has(id)));
  };

  const handleWarmup = async (ids: number[], topN: number) => {
    try {
      setError(null);
      const resp = await postJson<{ job_id: string }>("/api/operations/kindle/warmup", {
        category_ids: ids,
        top_n: topN,
      });
      setJobId(resp.job_id);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to start warmup");
    }
  };

  const handleCreateTopic = async () => {
    if (!newTitle.trim()) return;
    try {
      setError(null);
      const resp = await postJson<{ topic_id: number }>("/api/topics", {
        title: newTitle.trim(),
        category: newCategory,
      });
      setNewTitle("");
      navigate(`/topics/${resp.topic_id}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create topic");
    }
  };

  return (
    <section className="page">
      <Breadcrumb crumbs={[
        { label: "Kindle", to: "/kindle" },
        { label: "Manage categories" },
      ]} />
      <PageHeader
        eyebrow="Kindle Setup"
        title="Manage Kindle categories"
        subtitle="Choose tracked categories, warm up history, and understand how Kindle scans feed the discovery workflow."
      />

      {jobId && <JobConsole jobId={jobId} onDone={handleJobDone} />}

      {error && (
        <div className="callout error">
          <strong>Error.</strong>
          <span>{error}</span>
        </div>
      )}

      <div className="grid grid-2">
        <div className="card">
          <h3>Track a book/IP manually</h3>
          <p className="muted">Use this when a title didn’t come through the Kindle inbox but you still want to start a topic.</p>
          <div className="form-grid">
            <input
              placeholder="Title (book or IP)"
              value={newTitle}
              onChange={(e) => setNewTitle(e.target.value)}
            />
            <select value={newCategory} onChange={(e) => setNewCategory(e.target.value)}>
              {CATEGORY_OPTIONS.map((cat) => (
                <option key={cat} value={cat}>
                  {cat}
                </option>
              ))}
            </select>
            <button className="button" onClick={handleCreateTopic}>
              Create Topic
            </button>
          </div>
        </div>
        <div className="card accent">
          <h3>How this works</h3>
          <p className="muted">We use the Keepa API to pull bestseller rankings for the Kindle categories you track.</p>
          <p className="muted">Those rankings are stored as BSR history so the app can spot unusual organic movement over time.</p>
          <p className="muted">When a title breaks out, it shows up in the Kindle inbox on the <Link to="/kindle">main scan page</Link>, where you can review it and promote it into a topic.</p>
        </div>
      </div>

      <div className="card">
        <h3>Choose Kindle categories</h3>
        <p className="muted">Pick the specific Kindle bestseller categories you want to track.</p>
        <div className="category-transfer">
          <div className="transfer-panel">
            <div className="transfer-header">
              <strong>Available</strong>
              <span className="muted">{availableCategories.length} items</span>
            </div>
            <input
              placeholder="Search available"
              value={categorySearch}
              onChange={(e) => setCategorySearch(e.target.value)}
            />
            <label className="transfer-filter">
              Group
              <select value={groupFilter} onChange={(e) => setGroupFilter(e.target.value)}>
                {groupOptions.map((group) => (
                  <option key={group} value={group}>
                    {group}
                  </option>
                ))}
              </select>
            </label>
            <div className="transfer-list">
              {availableCategories.map((cat) => (
                <CheckboxField
                  key={cat.id}
                  className="category-item"
                  checked={selectedAvailable.includes(cat.id)}
                  onChange={() =>
                    setSelectedAvailable((prev) =>
                      prev.includes(cat.id) ? prev.filter((id) => id !== cat.id) : [...prev, cat.id]
                    )
                  }
                >
                  <>
                    <span>
                      {cat.category_path ?? `${cat.parent_path ?? "Other"} · ${cat.category_name}`}
                    </span>
                    <span className="muted">{cat.amazon_node_id}</span>
                  </>
                </CheckboxField>
              ))}
              {!availableCategories.length && <p className="muted">No matches.</p>}
            </div>
            <div className="button-row">
              <button className="button ghost" onClick={addAllFiltered}>
                Add all filtered
              </button>
            </div>
          </div>

          <div className="transfer-actions">
            <button className="button" onClick={addSelected} disabled={!selectedAvailable.length}>
              Add →
            </button>
            <button className="button ghost" onClick={removeSelected} disabled={!selectedTracked.length}>
              ← Remove
            </button>
          </div>

          <div className="transfer-panel">
            <div className="transfer-header">
              <strong>Tracked</strong>
              <span className="muted">{trackedCategories.length} items</span>
            </div>
            <input
              placeholder="Search tracked"
              value={trackedSearch}
              onChange={(e) => setTrackedSearch(e.target.value)}
            />
            <div className="transfer-list">
              {trackedCategories.map((cat) => (
                <CheckboxField
                  key={cat.id}
                  className="category-item"
                  checked={selectedTracked.includes(cat.id)}
                  onChange={() =>
                    setSelectedTracked((prev) =>
                      prev.includes(cat.id) ? prev.filter((id) => id !== cat.id) : [...prev, cat.id]
                    )
                  }
                >
                  <>
                    <span>
                      {cat.category_path ?? `${cat.parent_path ?? "Other"} · ${cat.category_name}`}
                    </span>
                    <span className="muted">{cat.amazon_node_id}</span>
                  </>
                </CheckboxField>
              ))}
              {!trackedCategories.length && <p className="muted">No tracked categories.</p>}
            </div>
            <div className="button-row">
              <button className="button ghost" onClick={removeAllFiltered}>
                Remove all filtered
              </button>
            </div>
          </div>
        </div>

        <div className="button-row">
          <button className="button" onClick={handleSaveCategories}>
            Save categories
          </button>
        </div>
      </div>

      <div className="card">
        <h3>Warm up Kindle history</h3>
        <p className="muted">Backfill 30+ days of history for tracked categories that need it.</p>
        {needsWarmup.length ? (
          <WarmupPanel categories={needsWarmup} onRun={handleWarmup} />
        ) : (
          <p className="muted">All tracked categories already have 30+ days of history.</p>
        )}
      </div>

      <BookSearchBar onNavigate={(topicId) => navigate(`/topics/${topicId}`)} />
    </section>
  );
}

function WarmupPanel({
  categories,
  onRun,
}: {
  categories: KindleCategoryHistory[];
  onRun: (ids: number[], topN: number) => void;
}) {
  const [selected, setSelected] = useState<number[]>(categories.map((c) => c.id));
  const [topN, setTopN] = useState(50);

  return (
    <div className="warmup">
      <select
        multiple
        value={selected.map(String)}
        onChange={(e) => {
          const values = Array.from(e.target.selectedOptions).map((opt) => Number(opt.value));
          setSelected(values);
        }}
      >
        {categories.map((cat) => (
          <option key={cat.id} value={cat.id}>
            {cat.category_name} ({cat.amazon_node_id})
          </option>
        ))}
      </select>
      <div className="warmup-actions">
        <label>
          Top N
          <input type="number" min={10} max={200} value={topN} onChange={(e) => setTopN(Number(e.target.value))} />
        </label>
        <button className="button" disabled={!selected.length} onClick={() => onRun(selected, topN)}>
          Warm up selected
        </button>
      </div>
    </div>
  );
}
