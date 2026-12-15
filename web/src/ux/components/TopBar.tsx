import React from "react";
import { Link } from "react-router-dom";
import {
  Activity,
  Eye,
  LogIn,
  LogOut,
  PanelRightOpen,
  RefreshCw,
  ShieldCheck,
} from "lucide-react";
import type { AuthUser, MapLens } from "../types";
import { ThemeToggle } from "./ThemeToggle";

interface TopBarProps {
  onSync: () => Promise<void>;
  syncing: boolean;
  syncStage: string | null;
  user: AuthUser | null;
  onLogout: () => Promise<void>;
  lens: MapLens;
  onLensChange: (l: MapLens) => void;
  consoleOpen: boolean;
  onToggleConsole: () => void;
}

export const TopBar: React.FC<TopBarProps> = ({
  onSync,
  syncing,
  syncStage,
  user,
  onLogout,
  lens,
  onLensChange,
  consoleOpen,
  onToggleConsole,
}) => {
  const isCentral = user?.role === "CENTRAL_OFFICER";
  const isState = user?.role === "STATE_OFFICER";

  return (
    <header className="pointer-events-auto relative z-30 inline-flex max-w-full flex-wrap items-center rounded bg-rail/50 backdrop-blur-lg border border-ash divide-x divide-ash overflow-hidden shadow-2xl">
      {/* Section 1: Active Officer / Public View Indicator */}
      {isCentral ? (
        <div className="flex h-9 items-center gap-2 px-3.5 text-xs font-semibold text-gold-text whitespace-nowrap leading-none">
          <ShieldCheck className="h-3.5 w-3.5 shrink-0" />
          <span>Central Officer</span>
          <span className="hidden md:inline text-stone font-medium">· MHI</span>
        </div>
      ) : isState ? (
        <div className="flex h-9 items-center gap-2 px-3.5 text-xs font-semibold text-gold-text whitespace-nowrap leading-none">
          <ShieldCheck className="h-3.5 w-3.5 shrink-0" />
          <span>{user.state_name || user.iso_code} Officer View</span>
        </div>
      ) : (
        <div className="flex h-9 items-center gap-2 px-3.5 text-xs font-semibold text-ivory whitespace-nowrap leading-none">
          <Eye className="h-3.5 w-3.5 text-gold-text shrink-0" />
          <span>Public Control Room</span>
        </div>
      )}

      {/* Section 2: Central Mode Lens Switch */}
      {isCentral && (
        <div
          role="group"
          aria-label="Central mode map lens"
          className="hidden lg:flex h-9 items-stretch divide-x divide-ash/60 bg-graphite"
        >
          {(["disparity", "proposals", "allocation", "progress"] as MapLens[]).map((l) => (
            <button
              key={l}
              type="button"
              onClick={() => onLensChange(l)}
              className={`flex items-center px-3 text-xs font-semibold capitalize whitespace-nowrap leading-none transition-colors ${
                lens === l
                  ? "bg-champagne text-[#0E1418] font-bold"
                  : "text-stone hover:text-ivory hover:bg-charcoal"
              }`}
            >
              {l}
            </button>
          ))}
        </div>
      )}

      {/* Section 3: Telemetry Sync */}
      <button
        type="button"
        onClick={() => void onSync()}
        disabled={syncing}
        title={syncStage ? `Syncing: ${syncStage}` : "Sync external telemetry feeds"}
        className="flex h-9 items-center justify-center gap-2 px-3.5 text-xs font-medium text-ivory hover:bg-charcoal whitespace-nowrap leading-none transition-colors"
      >
        <RefreshCw className={`h-3.5 w-3.5 shrink-0 text-gold-text ${syncing ? "animate-spin" : ""}`} />
        <span>Sync</span>
      </button>

      {/* Section 4: Role Workspace / Console Trigger */}
      {isCentral && (
        <button
          type="button"
          onClick={onToggleConsole}
          className={`flex h-9 items-center gap-2 px-3.5 text-xs font-semibold whitespace-nowrap leading-none transition-colors ${
            consoleOpen
              ? "bg-champagne text-[#0E1418]"
              : "text-ivory hover:bg-charcoal hover:text-gold-text"
          }`}
        >
          <PanelRightOpen className="h-3.5 w-3.5 shrink-0" />
          <span>Console</span>
        </button>
      )}

      {isState && (
        <Link
          to={`/state/${user.iso_code || user.state_code}`}
          className="flex h-9 items-center gap-2 px-3.5 text-xs font-semibold text-gold-text hover:bg-charcoal whitespace-nowrap leading-none transition-colors"
        >
          <Activity className="h-3.5 w-3.5 shrink-0" />
          <span>{user.iso_code} Workspace</span>
        </Link>
      )}

      {/* Section 5: Light / Dark Theme Toggle */}
      <ThemeToggle variant="segment" />

      {/* Section 6: Auth Action */}
      {user ? (
        <button
          type="button"
          onClick={() => void onLogout()}
          title="Log out"
          className="flex h-9 items-center gap-2 px-3.5 text-xs font-medium text-stone hover:text-dusty-coral hover:bg-tint-coral whitespace-nowrap leading-none transition-colors"
        >
          <LogOut className="h-3.5 w-3.5 shrink-0" />
          <span>Logout</span>
        </button>
      ) : (
        <Link
          to="/login"
          className="flex h-9 items-center gap-2 px-4 text-xs font-bold bg-champagne text-[#0E1418] hover:brightness-110 whitespace-nowrap leading-none transition-all"
        >
          <LogIn className="h-3.5 w-3.5 shrink-0" />
          <span>Login</span>
        </Link>
      )}
    </header>
  );
};
