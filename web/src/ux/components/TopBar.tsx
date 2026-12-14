import React, { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import {
  Activity,
  BookOpen,
  Columns2,
  HelpCircle,
  LogIn,
  LogOut,
  PanelRightOpen,
  RefreshCw,
  Search,
  ShieldCheck,
  X,
  Zap,
} from "lucide-react";
import type { AuthUser, MapLens, ScenarioId, StateMetaEntry } from "../types";

interface TopBarProps {
  year: number;
  years: number[];
  scenario: ScenarioId;
  onYearChange: (y: number) => void;
  onScenarioChange: (s: ScenarioId) => void;
  states: StateMetaEntry[];
  onSelectState: (stateCode: string) => void;
  compareMode: boolean;
  onToggleCompare: () => void;
  onOpenStrategy: () => void;
  onSync: () => Promise<void>;
  syncing: boolean;
  syncStage: string | null;
  lastSyncIso: string;
  user: AuthUser | null;
  onLogout: () => Promise<void>;
  lens: MapLens;
  onLensChange: (l: MapLens) => void;
  consoleOpen: boolean;
  onToggleConsole: () => void;
}

const COMPACT_YEARS = [2026, 2027, 2028, 2029, 2030, 2032, 2035];

export const TopBar: React.FC<TopBarProps> = ({
  year,
  years,
  scenario,
  onYearChange,
  onScenarioChange,
  states,
  onSelectState,
  compareMode,
  onToggleCompare,
  onOpenStrategy,
  onSync,
  syncing,
  syncStage,
  lastSyncIso,
  user,
  onLogout,
  lens,
  onLensChange,
  consoleOpen,
  onToggleConsole,
}) => {
  const [query, setQuery] = useState("");
  const [searchFocused, setSearchFocused] = useState(false);

  const visibleYears = useMemo(() => {
    const set = new Set(years);
    const filtered = COMPACT_YEARS.filter((y) => set.has(y));
    return filtered.length > 0 ? filtered : years;
  }, [years]);

  const filteredStates = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return states.slice(0, 8);
    return states
      .filter(
        (s) =>
          s.state_name.toLowerCase().includes(q) ||
          s.iso_code.toLowerCase().includes(q),
      )
      .slice(0, 8);
  }, [query, states]);

  const isForecast = year > 2026;
  const isCentral = user?.role === "CENTRAL_OFFICER";
  const isState = user?.role === "STATE_OFFICER";

  return (
    <header className="pointer-events-auto relative z-30 flex flex-wrap items-center justify-between gap-2 rounded-xl px-3 py-2 ux-panel">
      {/* Brand + Year & Scenario Controls */}
      <div className="flex flex-wrap items-center gap-2.5">
        <Link
          to="/"
          className="flex items-center gap-2 pr-2 text-sm font-semibold tracking-tight text-[#E6EDF3] hover:text-teal-300 transition-colors"
        >
          <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-teal-500/15 text-[#2DD4BF] border border-teal-400/30">
            <Zap className="h-4 w-4" />
          </span>
          <span className="hidden sm:inline">EV Control Room</span>
        </Link>

        {/* Segmented Year Control */}
        <div
          role="group"
          aria-label="Target year"
          className="flex items-center rounded-lg bg-[#0E1217]/90 p-0.5 border border-white/10"
        >
          {visibleYears.map((y) => {
            const active = y === year;
            return (
              <button
                key={y}
                type="button"
                onClick={() => onYearChange(y)}
                className={`px-2.5 py-1 text-xs font-medium rounded-md tabular-nums transition-all duration-200 ${
                  active
                    ? "bg-[#2DD4BF] text-[#0E1217] font-semibold shadow-sm"
                    : "text-[#8B98A5] hover:text-[#E6EDF3]"
                }`}
              >
                {y === 2026 ? "Now" : y}
              </button>
            );
          })}
        </div>

        {/* Scenario Switch: appears ONLY in forecast mode */}
        {isForecast && (
          <div
            role="group"
            aria-label="Forecast scenario"
            className="ux-fade-up flex items-center rounded-lg bg-[#0E1217]/90 p-0.5 border border-sky-400/25"
          >
            {(["low", "base", "high"] as ScenarioId[]).map((sc) => (
              <button
                key={sc}
                type="button"
                onClick={() => onScenarioChange(sc)}
                className={`px-2 py-1 text-xs font-medium capitalize rounded-md transition-all duration-150 ${
                  scenario === sc
                    ? "bg-sky-400/25 text-sky-200 border border-sky-400/40"
                    : "text-[#8B98A5] hover:text-[#E6EDF3]"
                }`}
              >
                {sc}
              </button>
            ))}
          </div>
        )}

        {/* Compare curtain toggle (Now vs forecast) */}
        {isForecast && (
          <button
            type="button"
            onClick={onToggleCompare}
            title="Compare Now vs Forecast year with split curtain"
            className={`flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-xs font-medium border transition-colors ${
              compareMode
                ? "border-teal-400/60 bg-teal-500/20 text-teal-200"
                : "border-white/10 bg-[#0E1217]/70 text-[#8B98A5] hover:text-[#E6EDF3]"
            }`}
          >
            <Columns2 className="h-3.5 w-3.5" />
            <span className="hidden md:inline">Compare</span>
          </button>
        )}

        {/* Central Mode Lens Switch */}
        {isCentral && (
          <div
            role="group"
            aria-label="Central mode map lens"
            className="hidden xl:flex items-center rounded-lg bg-[#0E1217]/90 p-0.5 border border-teal-400/25"
          >
            {(["disparity", "proposals", "allocation", "progress"] as MapLens[]).map((l) => (
              <button
                key={l}
                type="button"
                onClick={() => onLensChange(l)}
                className={`px-2 py-1 text-xs font-medium capitalize rounded-md transition-all ${
                  lens === l
                    ? "bg-teal-500/25 text-teal-200 border border-teal-400/40"
                    : "text-[#8B98A5] hover:text-[#E6EDF3]"
                }`}
              >
                {l}
              </button>
            ))}
          </div>
        )}
      </div>

      {/* Right Tools: Search, Sync, Methodology, Role Chip */}
      <div className="flex flex-wrap items-center gap-2">
        {/* Search State Quick-Jump */}
        <div className="relative">
          <div className="flex items-center rounded-lg bg-[#0E1217]/90 border border-white/10 px-2.5 py-1 focus-within:border-teal-400/50 transition-colors">
            <Search className="h-3.5 w-3.5 text-[#8B98A5] mr-1.5 shrink-0" />
            <input
              type="text"
              value={query}
              onFocus={() => setSearchFocused(true)}
              onBlur={() => setTimeout(() => setSearchFocused(false), 180)}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Jump to State / UT..."
              aria-label="Search state or union territory"
              className="w-32 sm:w-40 bg-transparent text-xs text-[#E6EDF3] placeholder-[#8B98A5]/70 focus:outline-none"
            />
            {query && (
              <button
                type="button"
                aria-label="Clear search"
                onClick={() => setQuery("")}
                className="text-[#8B98A5] hover:text-[#E6EDF3]"
              >
                <X className="h-3 w-3" />
              </button>
            )}
          </div>
          {searchFocused && filteredStates.length > 0 && (
            <div className="absolute right-0 mt-1.5 w-60 rounded-xl bg-[#151B22] border border-white/15 shadow-2xl overflow-hidden z-50">
              {filteredStates.map((s) => (
                <button
                  key={s.state_code}
                  type="button"
                  onMouseDown={(e) => {
                    e.preventDefault();
                    onSelectState(s.state_code);
                    setQuery("");
                    setSearchFocused(false);
                  }}
                  className="flex w-full items-center justify-between px-3 py-2 text-left text-xs text-[#E6EDF3] hover:bg-teal-500/15 transition-colors"
                >
                  <span>{s.state_name}</span>
                  <span className="text-[10px] font-mono text-[#8B98A5]">{s.iso_code}</span>
                </button>
              ))}
            </div>
          )}
        </div>

        {/* How We Know Strategy Drawer Trigger */}
        <button
          type="button"
          onClick={onOpenStrategy}
          className="flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-xs font-medium text-[#8B98A5] hover:text-[#E6EDF3] border border-white/10 bg-[#0E1217]/70 transition-colors"
          title="Methodology, fan chart, backtest error & disparity formula"
        >
          <BookOpen className="h-3.5 w-3.5 text-[#2DD4BF]" />
          <span className="hidden lg:inline">How we know</span>
        </button>

        {/* Auto-sync Stub */}
        <button
          type="button"
          onClick={() => void onSync()}
          disabled={syncing}
          title={`Last sync: ${lastSyncIso.slice(0, 10)}`}
          className="flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-xs font-medium text-[#8B98A5] hover:text-[#E6EDF3] border border-white/10 bg-[#0E1217]/70 transition-colors"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${syncing ? "animate-spin text-[#2DD4BF]" : ""}`} />
          <span className="hidden lg:inline">{syncStage ?? "Sync"}</span>
        </button>

        <Link
          to="/help"
          aria-label="Methodology and help"
          className="flex items-center justify-center h-8 w-8 rounded-lg border border-white/10 bg-[#0E1217]/70 text-[#8B98A5] hover:text-[#E6EDF3] transition-colors"
          title="Data sources, methodology & provenance"
        >
          <HelpCircle className="h-4 w-4" />
        </Link>

        {/* Auth / Role / Console Toggle */}
        {isCentral && (
          <button
            type="button"
            onClick={onToggleConsole}
            className={`flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold border transition-all ${
              consoleOpen
                ? "bg-[#2DD4BF] text-[#0E1217] border-[#2DD4BF]"
                : "bg-teal-500/15 text-teal-200 border-teal-400/40 hover:bg-teal-500/25"
            }`}
          >
            <PanelRightOpen className="h-3.5 w-3.5" />
            <span>Central officer Console</span>
          </button>
        )}

        {isState && (
          <Link
            to={`/state/${user.iso_code || user.state_code}`}
            className="flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold bg-teal-500/15 text-teal-200 border border-teal-400/40 hover:bg-teal-500/25 transition-colors"
          >
            <Activity className="h-3.5 w-3.5" />
            <span>{user.iso_code} Workspace</span>
          </Link>
        )}

        {user ? (
          <div className="flex items-center gap-1.5 pl-1 border-l border-white/10">
            <span className="hidden xl:inline-flex items-center gap-1 text-xs text-[#8B98A5]">
              <ShieldCheck className="h-3.5 w-3.5 text-[#2DD4BF]" />
              {user.role === "CENTRAL_OFFICER" ? "MHI Officer" : `${user.iso_code} Nodal`}
            </span>
            <button
              type="button"
              onClick={() => void onLogout()}
              title="Log out"
              className="flex items-center gap-1 rounded-lg px-2 py-1.5 text-xs text-[#8B98A5] hover:text-rose-300 border border-white/10 bg-[#0E1217]/70 transition-colors"
            >
              <LogOut className="h-3.5 w-3.5" />
              <span className="hidden sm:inline">Logout</span>
            </button>
          </div>
        ) : (
          <Link
            to="/login"
            className="flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold bg-[#E6EDF3] text-[#0E1217] hover:bg-teal-300 transition-colors"
          >
            <LogIn className="h-3.5 w-3.5" />
            <span>Login</span>
          </Link>
        )}
      </div>
    </header>
  );
};
