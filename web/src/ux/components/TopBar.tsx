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
    <header className="pointer-events-auto relative z-30 flex flex-wrap items-center justify-between gap-2 rounded-xl px-3 py-2 ux-panel">
      {/* Left: Clear Active Officer / Public View Indicator + Central Lens Switch */}
      <div className="flex flex-wrap items-center gap-2.5">
        {isCentral ? (
          <div className="flex items-center gap-2 rounded-lg bg-teal-500/15 border border-teal-400/35 px-3 py-1.5 text-xs font-semibold text-[#5EEAD4]">
            <ShieldCheck className="h-4 w-4 shrink-0" />
            <span>Central Officer View</span>
            <span className="hidden sm:inline text-[#B8B1BE] font-medium">· MHI / ICAT</span>
          </div>
        ) : isState ? (
          <div className="flex items-center gap-2 rounded-lg bg-teal-500/15 border border-teal-400/35 px-3 py-1.5 text-xs font-semibold text-[#5EEAD4]">
            <ShieldCheck className="h-4 w-4 shrink-0" />
            <span>{user.state_name || user.iso_code} State Officer View</span>
          </div>
        ) : (
          <div className="flex items-center gap-2 rounded-lg bg-[#16141A]/85 border border-white/10 px-3 py-1.5 text-xs font-semibold text-[#E5E0EA]">
            <Eye className="h-3.5 w-3.5 text-[#2DD4BF] shrink-0" />
            <span>Public Control Room View</span>
          </div>
        )}

        {/* Central Mode Lens Switch */}
        {isCentral && (
          <div
            role="group"
            aria-label="Central mode map lens"
            className="hidden lg:flex items-center rounded-lg bg-[#16141A]/90 p-0.5 border border-teal-400/25"
          >
            {(["disparity", "proposals", "allocation", "progress"] as MapLens[]).map((l) => (
              <button
                key={l}
                type="button"
                onClick={() => onLensChange(l)}
                className={`px-2.5 py-1 text-xs font-medium capitalize rounded-md transition-all ${
                  lens === l
                    ? "bg-teal-500/25 text-[#5EEAD4] border border-teal-400/40"
                    : "text-[#B8B1BE] hover:text-[#F5F2EB]"
                }`}
              >
                {l}
              </button>
            ))}
          </div>
        )}
      </div>

      {/* Right: Sync, Officer Workspace/Console CTA, Login / Logout */}
      <div className="flex items-center gap-2">
        <button
          type="button"
          onClick={() => void onSync()}
          disabled={syncing}
          title="Sync external telemetry feeds"
          className="flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium text-[#D8D3DE] hover:text-[#F5F2EB] border border-white/15 bg-[#16141A]/85 transition-colors"
        >
          <RefreshCw className={`h-3.5 w-3.5 text-[#2DD4BF] ${syncing ? "animate-spin" : ""}`} />
          <span>{syncStage ?? "Sync"}</span>
        </button>

        {isCentral && (
          <button
            type="button"
            onClick={onToggleConsole}
            className={`flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold border transition-all ${
              consoleOpen
                ? "bg-[#2DD4BF] text-[#16141A] border-[#2DD4BF]"
                : "bg-teal-500/15 text-[#5EEAD4] border-teal-400/40 hover:bg-teal-500/25"
            }`}
          >
            <PanelRightOpen className="h-3.5 w-3.5" />
            <span>Console</span>
          </button>
        )}

        {isState && (
          <Link
            to={`/state/${user.iso_code || user.state_code}`}
            className="flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold bg-teal-500/15 text-[#5EEAD4] border border-teal-400/40 hover:bg-teal-500/25 transition-colors"
          >
            <Activity className="h-3.5 w-3.5" />
            <span>{user.iso_code} Workspace</span>
          </Link>
        )}

        {user ? (
          <button
            type="button"
            onClick={() => void onLogout()}
            title="Log out"
            className="flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium text-[#D8D3DE] hover:text-rose-300 border border-white/15 bg-[#16141A]/85 transition-colors"
          >
            <LogOut className="h-3.5 w-3.5" />
            <span>Logout</span>
          </button>
        ) : (
          <Link
            to="/login"
            className="flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-xs font-semibold bg-[#F5F2EB] text-[#16141A] hover:bg-[#5EEAD4] transition-colors"
          >
            <LogIn className="h-3.5 w-3.5" />
            <span>Login</span>
          </Link>
        )}
      </div>
    </header>
  );
};
