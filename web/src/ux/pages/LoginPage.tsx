import React, { useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { ArrowLeft, ArrowRight, KeyRound, Search, ShieldCheck, Zap } from "lucide-react";
import { useAuth } from "../AuthContext";
import { ThemeToggle } from "../components/ThemeToggle";

const LOOP_MS = 3800;
const SEGMENTS = 8;

function cubicPoint(
  t: number,
  p0: [number, number],
  p1: [number, number],
  p2: [number, number],
  p3: [number, number],
): [number, number] {
  const u = 1 - t;
  const tt = t * t;
  const uu = u * u;
  return [
    uu * u * p0[0] + 3 * uu * t * p1[0] + 3 * u * tt * p2[0] + tt * t * p3[0],
    uu * u * p0[1] + 3 * uu * t * p1[1] + 3 * u * tt * p2[1] + tt * t * p3[1],
  ];
}

/** Smooth continuous EV charging diorama matching Control Room palette */
const EvLoginShowcaseVisual: React.FC = () => {
  const [phase, setPhase] = useState(0);
  const startRef = useRef<number | null>(null);

  useEffect(() => {
    const reduced =
      typeof window !== "undefined" &&
      window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    if (reduced) {
      setPhase(0.75);
      return;
    }
    let raf = 0;
    const step = (now: number) => {
      if (startRef.current === null) startRef.current = now;
      setPhase(((now - startRef.current) % LOOP_MS) / LOOP_MS);
      raf = window.requestAnimationFrame(step);
    };
    raf = window.requestAnimationFrame(step);
    return () => window.cancelAnimationFrame(raf);
  }, []);

  // 0.00..0.18 arrive & park | 0.18..0.82 rapid charge 14% -> 100% | 0.82..1.00 charged surge & exit
  const isArriving = phase < 0.18;
  const isCharging = phase >= 0.18 && phase < 0.82;
  const isLeaving = phase >= 0.82;

  let carX = 112;
  if (isArriving) {
    const u = 1 - Math.pow(1 - phase / 0.18, 3);
    carX = -95 + (112 + 95) * u;
  } else if (isLeaving) {
    const u = Math.pow((phase - 0.82) / 0.18, 3);
    carX = 112 + 340 * u;
  }

  let soc = 0.16;
  if (isCharging) {
    soc = 0.16 + 0.84 * ((phase - 0.18) / (0.82 - 0.18));
  } else if (isLeaving) {
    soc = 1.0;
  }

  const litBars = Math.max(1, Math.min(SEGMENTS, Math.round(soc * SEGMENTS)));
  const accent = soc < 0.32 ? "#E47768" : soc < 0.65 ? "#E5AD55" : "#A3C9A5";
  const glow =
    soc < 0.32
      ? "rgba(228,119,104,0.35)"
      : soc < 0.65
        ? "rgba(229,173,85,0.35)"
        : "rgba(163,201,165,0.42)";

  let cableOut = 0;
  if (isCharging) {
    const cu = (phase - 0.18) / (0.82 - 0.18);
    if (cu < 0.1) cableOut = cu / 0.1;
    else if (cu > 0.92) cableOut = Math.max(0, 1 - (cu - 0.92) / 0.08);
    else cableOut = 1;
  }

  const cStart: [number, number] = [292, 118];
  const c1: [number, number] = [278, 160];
  const c2: [number, number] = [245, 158];
  const cEnd: [number, number] = [292 + (218 - 292) * cableOut, 118 + (136 - 118) * cableOut];
  const cablePath = `M ${cStart[0]} ${cStart[1]} C ${c1[0]} ${c1[1]}, ${c2[0]} ${c2[1]}, ${cEnd[0]} ${cEnd[1]}`;

  const wheelDeg = isArriving
    ? (phase / 0.18) * 420
    : isLeaving
      ? 420 + ((phase - 0.82) / 0.18) * 860
      : 420;

  return (
    <div className="relative rounded-md border border-ash bg-[#151B20] p-4 overflow-hidden">
      <div
        className="pointer-events-none absolute inset-0"
        style={{
          background: `radial-gradient(circle at 65% 42%, ${glow.replace("0.42", "0.14")}, transparent 65%)`,
        }}
      />

      <svg viewBox="0 0 380 198" className="relative w-full h-auto" aria-hidden="true">
        <defs>
          <filter id="loginGlow" x="-30%" y="-30%" width="160%" height="160%">
            <feGaussianBlur stdDeviation="2.4" result="b" />
            <feMerge>
              <feMergeNode in="b" />
              <feMergeNode in="SourceGraphic" />
            </feMerge>
          </filter>
          <linearGradient id="loginBeam" x1="0%" y1="50%" x2="100%" y2="50%">
            <stop offset="0%" stopColor={isLeaving ? "#EEF2F6" : "#A3C9A5"} stopOpacity="0.4" />
            <stop offset="100%" stopColor={isLeaving ? "#EEF2F6" : "#A3C9A5"} stopOpacity="0" />
          </linearGradient>
        </defs>

        {/* Subtle city silhouette */}
        <g opacity="0.2" fill="#2B3640">
          <rect x="20" y="96" width="18" height="62" rx="2" />
          <rect x="44" y="82" width="22" height="76" rx="2" />
          <rect x="74" y="104" width="16" height="54" rx="2" />
          <rect x="334" y="88" width="20" height="70" rx="2" />
        </g>

        {/* Elevated Segmented Battery Tower (top left of scene) */}
        <g transform="translate(26, 18)" style={{ filter: `drop-shadow(0 0 8px ${glow})` }}>
          <rect x="14" y="0" width="16" height="6" rx="2" fill="#2B3640" stroke="#3D4C59" />
          <rect
            x="2"
            y="6"
            width="40"
            height="68"
            rx="8"
            fill="#1B2228"
            stroke={isCharging || isLeaving ? accent : "#3D4C59"}
            strokeWidth="2"
          />
          <rect x="6" y="10" width="32" height="60" rx="5" fill="#101519" />
          {Array.from({ length: SEGMENTS }).map((_, i) => {
            const lit = i < litBars;
            const by = 62 - i * 6.9;
            return (
              <rect
                key={i}
                x="9"
                y={by}
                width="26"
                height="4.8"
                rx="1.6"
                fill={lit ? accent : "#1B2228"}
              />
            );
          })}
          {isCharging && (
            <path
              d="M25 25 L16 40 H22 L19 52 L29 36 H23 Z"
              fill="#EEF2F6"
              stroke="#101519"
              strokeWidth="1.2"
            />
          )}
        </g>

        {/* Highway asphalt */}
        <rect x="0" y="158" width="380" height="40" fill="#101519" />
        <line x1="0" y1="158" x2="380" y2="158" stroke="#3D4C59" strokeWidth="1.2" />
        {[24, 88, 152, 216, 280, 344].map((rx) => (
          <rect
            key={rx}
            x={rx}
            y="174"
            width="28"
            height="3"
            rx="1.5"
            fill={isLeaving ? "#A3C9A5" : "#3D4C59"}
          />
        ))}

        {/* Charging pad glow */}
        <ellipse
          cx="188"
          cy="161"
          rx="74"
          ry="7"
          fill={isCharging ? "rgba(163,201,165,0.2)" : "rgba(61,76,89,0.14)"}
        />

        {/* DC Fast Charger Pylon */}
        <g transform="translate(288, 60)">
          <rect x="3" y="92" width="40" height="6" rx="2" fill="#2B3640" />
          <rect
            x="8"
            y="10"
            width="30"
            height="82"
            rx="6"
            fill="#232C34"
            stroke={isCharging || isLeaving ? "#A3C9A5" : "#3D4C59"}
            strokeWidth="1.5"
          />
          <path d="M2 12 L44 12 L40 4 L6 4 Z" fill="#2B3640" />
          <rect x="13" y="20" width="20" height="22" rx="3" fill="#151B20" />
          <rect
            x="16"
            y={23 + 16 * (1 - soc)}
            width="14"
            height={Math.max(2, 16 * soc)}
            rx="1.5"
            fill={accent}
            filter="url(#loginGlow)"
          />
          <circle cx="4" cy="58" r="3.5" fill="#151B20" stroke="#A3C9A5" strokeWidth="1.4" />
        </g>

        {/* Charging Cable + Energy Orbs */}
        {cableOut > 0.05 && (
          <g>
            <path d={cablePath} fill="none" stroke="#101519" strokeWidth="5.2" strokeLinecap="round" />
            <path
              d={cablePath}
              fill="none"
              stroke="#A3C9A5"
              strokeWidth="2.4"
              strokeLinecap="round"
              filter="url(#loginGlow)"
            />
            {cableOut > 0.85 &&
              [0, 0.33, 0.66].map((off) => {
                const ot = (((phase - 0.18) * 5.8 + off) % 1 + 1) % 1;
                const [ox, oy] = cubicPoint(ot, cStart, c1, c2, cEnd);
                return <circle key={off} cx={ox} cy={oy} r="3.6" fill="#EEF2F6" filter="url(#loginGlow)" />;
              })}
          </g>
        )}

        {/* Parked/Animated EV */}
        <g transform={`translate(${carX}, 105)`}>
          {(isCharging || isLeaving) && (
            <ellipse
              cx="62"
              cy="50"
              rx={isLeaving ? 62 : 48}
              ry="5"
              fill={isCharging ? "rgba(163,201,165,0.28)" : "rgba(120,185,154,0.34)"}
              filter="url(#loginGlow)"
            />
          )}
          <polygon
            points={`118,26 ${118 + (isLeaving ? 110 : 65)},14 ${118 + (isLeaving ? 110 : 65)},42 118,32`}
            fill="url(#loginBeam)"
            opacity={isLeaving ? 0.95 : isArriving ? 0.55 : 0.28}
          />
          <path
            d="M 8 33 L 12 21 C 18 13, 32 6, 52 6 L 76 6 C 92 6, 106 15, 116 21 L 122 28 C 124 32, 122 40, 116 41 L 12 41 C 6 41, 5 37, 8 33 Z"
            fill="#2B3640"
            stroke={isCharging || isLeaving ? "#A3C9A5" : "#3D4C59"}
            strokeWidth="1.5"
          />
          <path
            d="M 31 20 C 37 12, 48 9, 60 9 L 74 9 C 86 9, 95 14, 102 20 Z"
            fill="#151B20"
            stroke="#3D4C59"
            strokeWidth="1"
          />
          <rect x="42" y="29" width="40" height="3.5" rx="1.75" fill="#151B20" />
          <rect
            x="42"
            y="29"
            width={Math.max(4, 40 * soc)}
            height="3.5"
            rx="1.75"
            fill={accent}
            filter="url(#loginGlow)"
          />
          <circle
            cx="104"
            cy="32"
            r="3"
            fill={isCharging ? "#A3C9A5" : "#1B2228"}
            stroke="#EEF2F6"
            strokeWidth="0.9"
          />
          {[28, 96].map((wx) => (
            <g key={wx} transform={`translate(${wx}, 41)`}>
              <circle r="10.5" fill="#151B20" stroke="#3D4C59" strokeWidth="2" />
              <circle r="6" fill="#1B2228" stroke={isLeaving ? "#A3C9A5" : "#9AA9B8"} strokeWidth="1.1" />
              <g transform={`rotate(${wheelDeg})`}>
                <line x1="-4.8" y1="0" x2="4.8" y2="0" stroke="#9AA9B8" strokeWidth="1.2" />
                <line x1="0" y1="-4.8" x2="0" y2="4.8" stroke="#9AA9B8" strokeWidth="1.2" />
              </g>
            </g>
          ))}
        </g>
      </svg>
    </div>
  );
};

export const LoginPage: React.FC = () => {
  const { login, demoMode, demoAccounts } = useAuth();
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const nextPath = searchParams.get("next");

  const [tab, setTab] = useState<"portal" | "credentials">(demoMode ? "portal" : "credentials");
  const [stateFilter, setStateFilter] = useState("");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState<string | null>(null);

  useEffect(() => {
    if (demoMode && demoAccounts.length > 0 && tab === "credentials" && !username) {
      setTab("portal");
    }
  }, [demoMode, demoAccounts.length]);

  const centralAccount = useMemo(
    () => demoAccounts.find((a) => a.role === "CENTRAL_OFFICER") ?? null,
    [demoAccounts],
  );

  const stateAccounts = useMemo(() => {
    const list = demoAccounts.filter((a) => a.role === "STATE_OFFICER");
    const q = stateFilter.trim().toLowerCase();
    if (!q) return list;
    return list.filter(
      (a) =>
        a.label.toLowerCase().includes(q) ||
        (a.iso_code ?? a.state_code ?? "").toLowerCase().includes(q) ||
        a.username.toLowerCase().includes(q),
    );
  }, [demoAccounts, stateFilter]);

  const routeAfterLogin = (role: string, isoCode?: string | null, rawCode?: string | null) => {
    if (role === "CENTRAL_OFFICER") {
      navigate(nextPath?.startsWith("/?console") ? nextPath : "/?console=inbox");
      return;
    }
    const targetCode = isoCode || rawCode || "";
    navigate(`/state/${targetCode}`);
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setSubmitting("credentials");
    try {
      const u = await login(username, password);
      routeAfterLogin(u.role, u.iso_code, u.state_code);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Sign-in failed");
    } finally {
      setSubmitting(null);
    }
  };

  const handleQuickSignIn = async (acctUsername: string, role: string) => {
    setError(null);
    setSubmitting(acctUsername);
    const pw = role === "CENTRAL_OFFICER" ? "VidyutCentral@2026" : "VidyutState@2026";
    try {
      const u = await login(acctUsername, pw);
      routeAfterLogin(u.role, u.iso_code, u.state_code);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Login failed");
    } finally {
      setSubmitting(null);
    }
  };

  return (
    <div className="min-h-screen bg-graphite text-ivory flex items-center justify-center p-4 sm:p-6 lg:p-8">
      <div className="w-full max-w-6xl space-y-5">
        <div className="flex items-center justify-between">
          <Link
            to="/"
            className="inline-flex items-center gap-1.5 rounded border border-ash bg-rail px-3.5 py-1.5 text-xs font-medium text-ivory hover:text-gold-text hover:bg-charcoal transition-colors"
          >
            <ArrowLeft className="h-3.5 w-3.5" />
            <span>Back to Control Room</span>
          </Link>
          <ThemeToggle />
        </div>

        <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-stretch">
          {/* Left Panel: Animated EV Fast-Charging Station Showcase */}
          <section className="lg:col-span-5 bg-rail border border-ash rounded-md p-6 flex flex-col justify-between gap-6 shadow-2xl">
            <div className="space-y-4">
              <div className="flex items-center gap-3">
                <span className="flex h-10 w-10 items-center justify-center rounded bg-tint-gold border border-champagne/50 text-gold-text shrink-0">
                  <Zap className="h-5 w-5" />
                </span>
                <div>
                  <div className="text-[10.5px] font-bold uppercase tracking-[0.18em] text-gold-text">
                    VidyutPath Planning Portal
                  </div>
                  <h1 className="text-xl font-extrabold tracking-tight text-ivory">
                    Officer Access Gateway
                  </h1>
                </div>
              </div>

              <p className="text-xs text-stone leading-relaxed">
                Sign in as the Central Ministry officer to review proposals and release national funds,
                or enter any State / UT workspace to build district-level EV charging plans.
              </p>

              <EvLoginShowcaseVisual />
            </div>

            <div className="grid grid-cols-2 divide-x divide-ash border border-ash rounded bg-graphite text-xs overflow-hidden">
              <div className="p-3">
                <div className="text-[10px] uppercase tracking-wider text-stone">Central Portal</div>
                <div className="font-bold text-gold-text mt-0.5">MHI / ICAT</div>
                <div className="text-[11px] text-stone mt-0.5">Review · Allocate · Monitor</div>
              </div>
              <div className="p-3">
                <div className="text-[10px] uppercase tracking-wider text-stone">State Coverage</div>
                <div className="font-bold text-ivory mt-0.5">36 States & UTs</div>
                <div className="text-[11px] text-stone mt-0.5">Assess · Propose · Rollout</div>
              </div>
            </div>
          </section>

          {/* Right Panel: Direct Central + All 36 States Login Grid OR Manual Credentials */}
          <section className="lg:col-span-7 bg-rail border border-ash rounded-md p-6 flex flex-col gap-5 shadow-2xl">
            <div className="flex flex-wrap items-center justify-between gap-3 border-b border-ash/70 pb-3.5">
              <div className="inline-flex rounded bg-graphite p-1 border border-ash">
                {demoMode && demoAccounts.length > 0 && (
                  <button
                    type="button"
                    onClick={() => setTab("portal")}
                    className={`rounded px-3.5 py-1.5 text-xs font-semibold transition-all ${
                      tab === "portal"
                        ? "bg-champagne text-[#0E1418]"
                        : "text-stone hover:text-ivory"
                    }`}
                  >
                    Officer Quick Sign-In
                  </button>
                )}
                <button
                  type="button"
                  onClick={() => setTab("credentials")}
                  className={`rounded px-3.5 py-1.5 text-xs font-semibold transition-all ${
                    tab === "credentials"
                      ? "bg-champagne text-[#0E1418]"
                      : "text-stone hover:text-ivory"
                  }`}
                >
                  Username & Password
                </button>
              </div>
              <span className="text-[11px] text-stone">Seeded Officer Roles</span>
            </div>

            {error && (
              <div className="border-l-[3px] border-l-dusty-coral bg-tint-coral px-3.5 py-2.5 text-xs text-dusty-coral">
                {error}
              </div>
            )}

            {tab === "portal" && demoMode && demoAccounts.length > 0 ? (
              <div className="space-y-5 flex-1 flex flex-col">
                {/* Central Officer Hero Login Button */}
                {centralAccount && (
                  <button
                    type="button"
                    disabled={submitting !== null}
                    onClick={() => void handleQuickSignIn(centralAccount.username, centralAccount.role)}
                    className="group w-full rounded bg-graphite border border-champagne/50 p-4 flex items-center justify-between gap-3 text-left hover:border-champagne hover:bg-tint-gold transition-all disabled:opacity-50"
                  >
                    <div className="flex items-center gap-3 min-w-0">
                      <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded bg-champagne text-[#0E1418]">
                        <ShieldCheck className="h-5 w-5" />
                      </span>
                      <div className="min-w-0">
                        <div className="flex items-center gap-2">
                          <span className="text-sm font-extrabold text-ivory">
                            Central Officer Login (MHI / ICAT)
                          </span>
                          <span className="rounded bg-tint-gold border border-champagne/40 px-2 py-0.5 text-[10px] font-bold text-gold-text">
                            ALL INDIA
                          </span>
                        </div>
                        <div className="text-xs text-stone truncate mt-0.5">
                          {centralAccount.hint}
                        </div>
                      </div>
                    </div>
                    <span className="inline-flex items-center gap-1 rounded bg-champagne px-3.5 py-1.5 text-xs font-bold text-[#0E1418] shrink-0 group-hover:opacity-90">
                      <span>{submitting === centralAccount.username ? "Entering..." : "Enter"}</span>
                      <ArrowRight className="h-3.5 w-3.5" />
                    </span>
                  </button>
                )}

                {/* All 36 States & Union Territories Login Grid */}
                <div className="space-y-3 flex-1 flex flex-col min-h-0">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <h2 className="text-xs font-bold uppercase tracking-wider text-stone">
                        State & UT Nodal Officer Logins ({stateAccounts.length})
                      </h2>
                    </div>
                    <div className="relative w-full sm:w-64">
                      <Search className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 h-3.5 w-3.5 text-stone" />
                      <input
                        type="text"
                        value={stateFilter}
                        onChange={(e) => setStateFilter(e.target.value)}
                        placeholder="Search any State or UT..."
                        className="w-full rounded bg-graphite border border-ash pl-8 pr-3 py-1.5 text-xs text-ivory placeholder:text-stone/60 focus:border-champagne focus:outline-none"
                      />
                    </div>
                  </div>

                  <div className="grid grid-cols-2 sm:grid-cols-3 gap-2 max-h-[340px] overflow-y-auto pr-1">
                    {stateAccounts.map((acc) => {
                      const iso = acc.iso_code || acc.state_code || "";
                      const isBusy = submitting === acc.username;
                      return (
                        <button
                          key={acc.username}
                          type="button"
                          disabled={submitting !== null}
                          onClick={() => void handleQuickSignIn(acc.username, acc.role)}
                          className="group flex items-center gap-2 rounded border border-ash bg-graphite px-2.5 py-2 text-left hover:border-champagne/60 hover:bg-tint-gold transition-all disabled:opacity-50"
                        >
                          <span className="shrink-0 flex h-7 w-8 items-center justify-center rounded-sm bg-charcoal text-[10.5px] font-extrabold text-gold-text group-hover:bg-champagne group-hover:text-[#0E1418] transition-colors">
                            {iso}
                          </span>
                          <span className="min-w-0 flex-1 text-xs font-semibold text-ivory truncate">
                            {isBusy ? "Signing in..." : acc.label}
                          </span>
                        </button>
                      );
                    })}
                    {stateAccounts.length === 0 && (
                      <div className="col-span-full py-6 text-center text-xs text-stone">
                        No state matches "{stateFilter}".
                      </div>
                    )}
                  </div>
                </div>
              </div>
            ) : (
              <form onSubmit={handleSubmit} className="space-y-4 max-w-md my-auto">
                <div>
                  <label className="block text-xs font-semibold text-stone mb-1.5">Username</label>
                  <input
                    type="text"
                    required
                    value={username}
                    onChange={(e) => setUsername(e.target.value)}
                    placeholder="e.g. state_mh, state_up, or central_mhi"
                    className="w-full rounded bg-graphite border border-ash px-3.5 py-2.5 text-sm text-ivory placeholder:text-stone/60 focus:border-champagne focus:outline-none"
                  />
                </div>

                <div>
                  <label className="block text-xs font-semibold text-stone mb-1.5">Password</label>
                  <input
                    type="password"
                    required
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    placeholder="Enter officer password"
                    className="w-full rounded bg-graphite border border-ash px-3.5 py-2.5 text-sm text-ivory placeholder:text-stone/60 focus:border-champagne focus:outline-none"
                  />
                </div>

                <button
                  type="submit"
                  disabled={submitting !== null}
                  className="w-full flex items-center justify-center gap-2 rounded bg-champagne py-2.5 text-sm font-bold text-[#0E1418] hover:bg-ivory hover:text-graphite transition-colors disabled:opacity-50"
                >
                  <KeyRound className="h-4 w-4" />
                  <span>{submitting === "credentials" ? "Verifying session..." : "Sign In"}</span>
                </button>
              </form>
            )}
          </section>
        </div>
      </div>
    </div>
  );
};
