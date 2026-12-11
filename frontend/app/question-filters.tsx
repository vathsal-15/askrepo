import { sourceLabels, type Filters, type SourceKind } from "../lib/api";

export function QuestionFilters({ filters, setFilters }: { filters: Filters; setFilters: (filters: Filters) => void }) {
  const active = Object.values(filters).some(Boolean);
  return (
    <details className="filters">
      <summary>Source filters {active && <span className="active-filters">Active</span>}</summary>
      <div className="filter-fields">
        <label>Source type
          <select
            value={filters.kinds?.[0] || ""}
            onChange={(event) => setFilters({ ...filters, kinds: event.target.value ? [event.target.value as SourceKind] : undefined })}
          >
            <option value="">All sources</option>
            {Object.entries(sourceLabels).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </select>
        </label>
        <label>Author
          <input value={filters.author || ""} onChange={(event) => setFilters({ ...filters, author: event.target.value })} maxLength={120} placeholder="Name or GitHub handle" />
        </label>
        <label>File or folder
          <input value={filters.path || ""} onChange={(event) => setFilters({ ...filters, path: event.target.value })} maxLength={400} placeholder="src/" />
        </label>
        <label>From
          <input type="date" value={filters.since || ""} onChange={(event) => setFilters({ ...filters, since: event.target.value || undefined })} />
        </label>
        <label>Through
          <input type="date" value={filters.until || ""} onChange={(event) => setFilters({ ...filters, until: event.target.value || undefined })} />
        </label>
        {active && <button type="button" className="secondary-button" onClick={() => setFilters({})}>Clear filters</button>}
      </div>
    </details>
  );
}
