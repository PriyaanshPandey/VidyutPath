import React, { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import {
  ArrowRight,
  BookOpen,
  Fuel,
  HelpCircle,
  KeyRound,
  Layers,
  Search,
  ShieldCheck,
  User,
  Zap,
} from "lucide-react";
import { useAuth } from "../AuthContext";
import { useTheme } from "../ThemeContext";
import { ThemeToggle } from "../components/ThemeToggle";
import evLoginBgDark from "../../assets/ev-login-bg.png";
import evLoginBgLight from "../../assets/ev-login-bg-light.png";

const FEATURED_STATES_DARK = ["MH", "KA", "TN", "UP", "DL", "GJ", "RJ", "HR", "MP"];

const TOP5_LIGHT_STATES: Array<{ iso: string; fleet: string }> = [
  { iso: "UP", fleet: "1.31M" },
  { iso: "MH", fleet: "0.59M" },
  { iso: "KA", fleet: "0.52M" },
  { iso: "BR", fleet: "0.41M" },
  { iso: "DL", fleet: "0.39M" },
];

const AshokaEmblem: React.FC<{ isLight: boolean }> = ({ isLight }) => (
  <svg
    viewBox="0 0 36 44"
    className={`h-8 w-7 shrink-0 ${isLight ? "text-[#0F172A]/90" : "text-[#EEF2F6]/90"}`}
    fill="currentColor"
    aria-hidden="true"
  >
    <path d="M18 3c-2.2 0-4 1.7-4 3.8 0 1 .4 1.9 1.1 2.6-.9.7-1.6 1.8-1.6 3.1v4.2h9v-4.2c0-1.3-.7-2.4-1.6-3.1.7-.7 1.1-1.6 1.1-2.6C22 4.7 20.2 3 18 3zm-6.5 15.5c-1.4 0-2.5 1.1-2.5 2.5v5.5h3.5v-5.5c0-.6.4-1 1-1h9c.6 0 1 .4 1 1v5.5H27V21c0-1.4-1.1-2.5-2.5-2.5h-13zm-2 9.5h17v2.2h-17V28zm2.2 3.5h12.6l-1.3 4.5H13l-1.3-4.5zm1.8 6h9v1.8h-9v-1.8z" />
    <circle cx="18" cy="23.5" r="2.2" fill="none" stroke="currentColor" strokeWidth="1.1" />
  </svg>
);

export const LoginPage: React.FC = () => {
  const { login, demoMode, demoAccounts } = useAuth();
  const { isLight } = useTheme();
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const nextPath = searchParams.get("next");

  const [tab, setTab] = useState<"portal" | "credentials">(demoMode ? "portal" : "credentials");
  const [showAllStates, setShowAllStates] = useState(false);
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

  const allStateAccounts = useMemo(
    () => demoAccounts.filter((a) => a.role === "STATE_OFFICER"),
    [demoAccounts],
  );

  const stateByIso = useMemo(
    () =>
      new Map(
        allStateAccounts.map((a) => [(a.iso_code || a.state_code || "").toUpperCase(), a]),
      ),
    [allStateAccounts],
  );

  const displayedStates = useMemo(() => {
    const q = stateFilter.trim().toLowerCase();
    if (q) {
      return allStateAccounts.filter(
        (a) =>
          a.label.toLowerCase().includes(q) ||
          (a.iso_code ?? a.state_code ?? "").toLowerCase().includes(q) ||
          a.username.toLowerCase().includes(q),
      );
    }
    if (showAllStates) return allStateAccounts;

    const picked = FEATURED_STATES_DARK.map((code) => stateByIso.get(code)).filter(
      (a): a is (typeof allStateAccounts)[number] => Boolean(a),
    );
    return picked.length >= 6 ? picked : allStateAccounts.slice(0, 9);
  }, [allStateAccounts, showAllStates, stateByIso, stateFilter]);

  const top5LightItems = useMemo(
    () =>
      TOP5_LIGHT_STATES.map((item, idx) => {
        const acc = stateByIso.get(item.iso);
        return acc ? { ...item, rank: idx + 1, acc } : null;
      }).filter((x): x is { iso: string; fleet: string; rank: number; acc: (typeof allStateAccounts)[number] } =>
        Boolean(x),
      ),
    [stateByIso],
  );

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

  const showTop5RankedLight = isLight && !showAllStates && !stateFilter.trim();

  return (
    <div
      className={`relative min-h-screen overflow-hidden flex flex-col transition-colors ${
        isLight ? "bg-[#F4FAF6] text-[#0F172A]" : "bg-[#101519] text-[#EEF2F6]"
      }`}
    >
      {/* Full-bleed EV background (Dark: Teal Glow Sunset | Light: Minimal Mint Landscape) */}
      <img
        src={isLight ? evLoginBgLight : evLoginBgDark}
        alt=""
        className="pointer-events-none absolute inset-0 h-full w-full object-cover object-left-bottom"
        aria-hidden="true"
      />
      {/* Scrim tuned per theme so bottom-left EV landscape & right India/solar artwork stay vivid */}
      <div
        className="pointer-events-none absolute inset-0"
        style={{
          background: isLight
            ? "radial-gradient(ellipse 46% 42% at 24% 36%, rgba(255,255,255,0.52) 0%, rgba(255,255,255,0.12) 60%, rgba(255,255,255,0) 100%)"
            : "linear-gradient(110deg, rgba(16,21,25,0.68) 0%, rgba(21,27,32,0.22) 44%, rgba(16,21,25,0.58) 100%)",
        }}
        aria-hidden="true"
      />

      {/* Top Navigation Bar */}
      <header
        className={`relative z-10 border-b backdrop-blur-md ${
          isLight
            ? "border-[#DCE8E0] bg-white/85"
            : "border-[#3D4C59]/60 bg-[#101519]/75"
        }`}
      >
        <div className="mx-auto flex max-w-[1380px] items-center justify-between gap-4 px-5 py-3 sm:px-8">
          <div className="flex items-center gap-3 sm:gap-4 min-w-0">
            <div className="flex items-center gap-2 shrink-0">
              <AshokaEmblem isLight={isLight} />
              <div className="leading-tight">
                <div className={`text-[11px] font-semibold ${isLight ? "text-[#0F172A]" : "text-[#EEF2F6]"}`}>
                  भारत सरकार
                </div>
                <div className={`text-[10px] ${isLight ? "text-[#475569]" : "text-[#9AA9B8]"}`}>
                  Government of India
                </div>
              </div>
            </div>

            <span className={`h-6 w-px hidden sm:block ${isLight ? "bg-[#CBD5DE]" : "bg-[#3D4C59]"}`} />

            <div className="flex items-center gap-3 min-w-0">
              <span
                className={`text-lg font-extrabold tracking-tight shrink-0 ${
                  isLight ? "text-[#0F172A]" : "text-[#EEF2F6]"
                }`}
              >
                Vidyut<span className={isLight ? "text-[#138644]" : "text-[#8CE07A]"}>Path</span>
              </span>
              <span className={`h-5 w-px hidden md:block ${isLight ? "bg-[#CBD5DE]" : "bg-[#3D4C59]"}`} />
              <span
                className={`hidden md:inline text-xs font-medium truncate ${
                  isLight ? "text-[#334155]" : "text-[#DCE4EC]/80"
                }`}
              >
                National EV Charging Infrastructure Planning Portal
              </span>
            </div>
          </div>

          <div className="flex items-center gap-2.5 shrink-0">
            <Link
              to="/"
              className={`inline-flex items-center gap-1.5 rounded-full border px-3.5 py-1.5 text-xs font-medium transition-colors ${
                isLight
                  ? "border-[#CBD5DE] bg-white text-[#0F172A] hover:border-[#138644] hover:text-[#138644]"
                  : "border-[#3D4C59] bg-[#1B2228]/80 text-[#EEF2F6] hover:border-[#8CE07A]/70 hover:text-[#8CE07A]"
              }`}
            >
              <BookOpen className="h-3.5 w-3.5" />
              <span>Public Control Room</span>
            </Link>
            <Link
              to="/help"
              className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-1.5 text-xs font-medium transition-colors ${
                isLight ? "text-[#475569] hover:text-[#0F172A]" : "text-[#9AA9B8] hover:text-[#EEF2F6]"
              }`}
            >
              <HelpCircle className="h-3.5 w-3.5" />
              <span>Help</span>
            </Link>
            <ThemeToggle />
          </div>
        </div>
      </header>

      {/* Main Hero + Glassmorphic Sign-In Layout */}
      <main className="relative z-10 flex-1 flex items-center">
        <div className="mx-auto w-full max-w-[1380px] px-5 py-8 sm:px-8 lg:py-10">
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-8 lg:gap-10 items-center">
            {/* Left Hero Copy + National KPIs (lifted cleanly into upper-left sky above EV canopy) */}
            <section className={`lg:col-span-5 space-y-5 ${isLight ? "pb-16 lg:pb-40" : "pb-10 lg:pb-28"}`}>
              {isLight ? (
                <div className="inline-flex items-center gap-2 rounded-full border border-[#BBE5C8] bg-white/85 backdrop-blur-md px-3 py-1 text-[11px] font-semibold text-[#15803D] shadow-sm">
                  <span className="h-1.5 w-1.5 rounded-full bg-[#16A34A]" />
                  <span>MHI · ICAT National EV Infrastructure Console</span>
                </div>
              ) : (
                <div className="h-1 w-9 rounded-full bg-[#8CE07A]" />
              )}

              <div className="space-y-3">
                <h1
                  className={`text-4xl sm:text-5xl font-extrabold tracking-tight leading-[1.08] ${
                    isLight ? "text-[#0F172A]" : "text-[#EEF2F6]"
                  }`}
                >
                  Planning India’s
                  <br />
                  <span className={isLight ? "text-[#15803D]" : ""}>Electric Future</span>
                </h1>
                <p
                  className={`max-w-md text-sm sm:text-[15px] leading-relaxed ${
                    isLight ? "text-[#334155] font-medium" : "text-[#DCE4EC]/85"
                  }`}
                >
                  A national platform to review proposals, allocate resources and plan a reliable,
                  accessible and balanced EV charging network across India.
                </p>
              </div>

              <div className="flex flex-wrap items-center gap-3 pt-1">
                <div
                  className={`flex items-center gap-2.5 ${
                    isLight
                      ? "rounded-xl border border-[#CBE4D4] bg-white/82 backdrop-blur-md px-3.5 py-2 shadow-sm"
                      : "pr-3"
                  }`}
                >
                  <span
                    className={`flex h-9 w-9 items-center justify-center rounded-lg border ${
                      isLight
                        ? "border-[#BBE5C8] bg-[#ECFDF3] text-[#15803D]"
                        : "border-[#8CE07A]/40 bg-[#1D2C20]/80 text-[#8CE07A]"
                    }`}
                  >
                    <Zap className="h-4 w-4" />
                  </span>
                  <div>
                    <div className={`text-base font-extrabold leading-tight ${isLight ? "text-[#0F172A]" : "text-[#EEF2F6]"}`}>
                      6.40M
                    </div>
                    <div className={`text-[11px] ${isLight ? "text-[#475569]" : "text-[#9AA9B8]"}`}>
                      Active EV Fleet
                    </div>
                  </div>
                </div>

                <div
                  className={`flex items-center gap-2.5 ${
                    isLight
                      ? "rounded-xl border border-[#CBE4D4] bg-white/82 backdrop-blur-md px-3.5 py-2 shadow-sm"
                      : "pr-3"
                  }`}
                >
                  <span
                    className={`flex h-9 w-9 items-center justify-center rounded-lg border ${
                      isLight
                        ? "border-[#BBE5C8] bg-[#ECFDF3] text-[#15803D]"
                        : "border-[#8CE07A]/40 bg-[#1D2C20]/80 text-[#8CE07A]"
                    }`}
                  >
                    <Fuel className="h-4 w-4" />
                  </span>
                  <div>
                    <div className={`text-base font-extrabold leading-tight ${isLight ? "text-[#0F172A]" : "text-[#EEF2F6]"}`}>
                      26,703
                    </div>
                    <div className={`text-[11px] ${isLight ? "text-[#475569]" : "text-[#9AA9B8]"}`}>
                      Existing Chargers
                    </div>
                  </div>
                </div>

                <div
                  className={`flex items-center gap-2.5 ${
                    isLight
                      ? "rounded-xl border border-[#CBE4D4] bg-white/82 backdrop-blur-md px-3.5 py-2 shadow-sm"
                      : ""
                  }`}
                >
                  <span
                    className={`flex h-9 w-9 items-center justify-center rounded-lg border ${
                      isLight
                        ? "border-[#BBE5C8] bg-[#ECFDF3] text-[#15803D]"
                        : "border-[#8CE07A]/40 bg-[#1D2C20]/80 text-[#8CE07A]"
                    }`}
                  >
                    <Layers className="h-4 w-4" />
                  </span>
                  <div>
                    <div className={`text-base font-extrabold leading-tight ${isLight ? "text-[#0F172A]" : "text-[#EEF2F6]"}`}>
                      36
                    </div>
                    <div className={`text-[11px] ${isLight ? "text-[#475569]" : "text-[#9AA9B8]"}`}>
                      States &amp; UTs
                    </div>
                  </div>
                </div>
              </div>
            </section>

            {/* Right Glassmorphic Officer Sign In Card */}
            <section
              className={`lg:col-span-7 rounded-2xl border backdrop-blur-xl p-6 sm:p-7 flex flex-col gap-5 ${
                isLight
                  ? "border-white/90 ring-1 ring-[#16A34A]/15 bg-white/82 shadow-[0_20px_54px_rgba(16,68,38,0.10)]"
                  : "border-[#3D4C59]/80 bg-[#1B2228]/78 shadow-[0_24px_64px_rgba(0,0,0,0.55)]"
              }`}
            >
              {/* Card Header */}
              <div className="flex items-center gap-3.5">
                <span
                  className={`flex h-11 w-11 shrink-0 items-center justify-center rounded-xl border ${
                    isLight
                      ? "border-[#BCE3C8] bg-[#ECFDF3] text-[#138644]"
                      : "border-[#8CE07A]/40 bg-[#1D2C20]/80 text-[#8CE07A]"
                  }`}
                >
                  <User className="h-5 w-5" />
                </span>
                <div>
                  <h2 className={`text-xl font-bold tracking-tight ${isLight ? "text-[#0F172A]" : "text-[#EEF2F6]"}`}>
                    Officer Sign In
                  </h2>
                  <p className={`text-xs mt-0.5 ${isLight ? "text-[#475569]" : "text-[#9AA9B8]"}`}>
                    Access the planning portal as a Central or State / UT nodal officer.
                  </p>
                </div>
              </div>

              {/* Pill Tab Switcher */}
              <div
                className={`inline-flex w-full sm:w-auto self-start rounded-full border p-1 ${
                  isLight ? "border-[#D8E5DD] bg-[#F4FAF6]" : "border-[#3D4C59] bg-[#151B20]/85"
                }`}
              >
                {demoMode && demoAccounts.length > 0 && (
                  <button
                    type="button"
                    onClick={() => setTab("portal")}
                    className={`rounded-full px-5 py-1.5 text-xs font-semibold transition-all ${
                      tab === "portal"
                        ? isLight
                          ? "bg-[#138644] text-white shadow-sm"
                          : "bg-[#8CE07A] text-[#101519] shadow-sm"
                        : isLight
                          ? "text-[#475569] hover:text-[#0F172A]"
                          : "text-[#9AA9B8] hover:text-[#EEF2F6]"
                    }`}
                  >
                    Quick Access
                  </button>
                )}
                <button
                  type="button"
                  onClick={() => setTab("credentials")}
                  className={`rounded-full px-5 py-1.5 text-xs font-semibold transition-all ${
                    tab === "credentials"
                      ? isLight
                        ? "bg-[#138644] text-white shadow-sm"
                        : "bg-[#8CE07A] text-[#101519] shadow-sm"
                      : isLight
                        ? "text-[#475569] hover:text-[#0F172A]"
                        : "text-[#9AA9B8] hover:text-[#EEF2F6]"
                  }`}
                >
                  Username &amp; Password
                </button>
              </div>

              {error && (
                <div
                  className={`rounded-xl border px-3.5 py-2.5 text-xs ${
                    isLight
                      ? "bg-rose-50 border-rose-200 text-rose-800"
                      : "bg-[#E47768]/15 border-[#E47768]/45 text-[#EEF2F6]"
                  }`}
                >
                  {error}
                </div>
              )}

              {tab === "portal" && demoMode && demoAccounts.length > 0 ? (
                <div className="space-y-4 flex-1 flex flex-col">
                  {/* Central Officer Hero Card */}
                  {centralAccount && (
                    <button
                      type="button"
                      disabled={submitting !== null}
                      onClick={() => void handleQuickSignIn(centralAccount.username, centralAccount.role)}
                      className={`group w-full rounded-xl border p-4 flex items-center justify-between gap-3 text-left transition-all disabled:opacity-50 ${
                        isLight
                          ? "border-[#BCE3C8] bg-[#F4FBF6] hover:border-[#138644] hover:bg-[#EAF7EE]"
                          : "border-[#8CE07A]/45 bg-[#151B20]/80 hover:border-[#8CE07A] hover:bg-[#1D2C20]/65"
                      }`}
                    >
                      <div className="flex items-center gap-3.5 min-w-0">
                        <span
                          className={`flex h-10 w-10 shrink-0 items-center justify-center rounded-xl ${
                            isLight
                              ? "bg-[#DCF4E4] text-[#138644]"
                              : "bg-[#8CE07A] text-[#101519]"
                          }`}
                        >
                          <ShieldCheck className="h-5 w-5" />
                        </span>
                        <div className="min-w-0">
                          <div className="flex flex-wrap items-center gap-2">
                            <span className={`text-sm font-bold ${isLight ? "text-[#0F172A]" : "text-[#EEF2F6]"}`}>
                              Central Officer Login (MHI / ICAT)
                            </span>
                            <span
                              className={`rounded-full border px-2 py-0.5 text-[10px] font-bold tracking-wide ${
                                isLight
                                  ? "border-[#BCE3C8] bg-[#E3F5E9] text-[#138644]"
                                  : "border-[#8CE07A]/35 bg-[#1D2C20] text-[#8CE07A]"
                              }`}
                            >
                              ALL INDIA
                            </span>
                          </div>
                          <div className={`text-xs truncate mt-0.5 ${isLight ? "text-[#475569]" : "text-[#9AA9B8]"}`}>
                            All-India Console: Review Proposals, Allocate Funds &amp; Monitor Rollout
                          </div>
                        </div>
                      </div>
                      <span
                        className={`inline-flex items-center gap-1 rounded-full px-4 py-1.5 text-xs font-bold shrink-0 transition-colors ${
                          isLight
                            ? "bg-[#138644] text-white group-hover:bg-[#0F6E37]"
                            : "bg-[#8CE07A] text-[#101519] group-hover:bg-[#6ED484]"
                        }`}
                      >
                        <span>{submitting === centralAccount.username ? "Entering..." : "Enter"}</span>
                        <ArrowRight className="h-3.5 w-3.5" />
                      </span>
                    </button>
                  )}

                  {/* State & UT Nodal Officer Logins */}
                  <div className="space-y-3 flex-1 flex flex-col min-h-0">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <h3 className={`text-xs font-bold tracking-wide ${isLight ? "text-[#0F172A]" : "text-[#DCE4EC]"}`}>
                        {showTop5RankedLight
                          ? `Top 5 States (by EV Fleet) · Logins (${allStateAccounts.length})`
                          : `State & UT Nodal Officer Logins (${allStateAccounts.length})`}
                      </h3>
                      <button
                        type="button"
                        onClick={() => {
                          setShowAllStates((prev) => !prev);
                          if (showAllStates) setStateFilter("");
                        }}
                        className={`inline-flex items-center gap-1 text-xs font-semibold transition-colors ${
                          isLight
                            ? "text-[#138644] hover:text-[#0F6E37]"
                            : "text-[#8CE07A] hover:text-[#EEF2F6]"
                        }`}
                      >
                        <span>
                          {showAllStates
                            ? isLight
                              ? "Show Top 5"
                              : "Show Top 9"
                            : "View All"}
                        </span>
                        <ArrowRight className="h-3.5 w-3.5" />
                      </button>
                    </div>

                    {(isLight || showAllStates) && (
                      <div className="relative">
                        <Search
                          className={`pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 h-3.5 w-3.5 ${
                            isLight ? "text-[#64748B]" : "text-[#9AA9B8]"
                          }`}
                        />
                        <input
                          type="text"
                          value={stateFilter}
                          onChange={(e) => setStateFilter(e.target.value)}
                          placeholder="Search any State or UT..."
                          className={`w-full rounded-full border pl-8 pr-3 py-1.5 text-xs focus:outline-none ${
                            isLight
                              ? "bg-white border-[#CBD5DE] text-[#0F172A] placeholder:text-[#64748B] focus:border-[#138644]"
                              : "bg-[#151B20]/90 border-[#3D4C59] text-[#EEF2F6] placeholder:text-[#9AA9B8] focus:border-[#8CE07A]"
                          }`}
                        />
                      </div>
                    )}

                    {showTop5RankedLight && top5LightItems.length > 0 ? (
                      <div className="grid grid-cols-2 sm:grid-cols-5 gap-2.5">
                        {top5LightItems.map(({ iso, fleet, rank, acc }) => {
                          const isBusy = submitting === acc.username;
                          return (
                            <button
                              key={acc.username}
                              type="button"
                              disabled={submitting !== null}
                              onClick={() => void handleQuickSignIn(acc.username, acc.role)}
                              className="group rounded-xl border border-[#DCE8E0] bg-white px-3 py-3 text-center hover:border-[#138644] hover:bg-[#F4FBF6] transition-all disabled:opacity-50 flex flex-col items-center gap-1.5"
                            >
                              <div className="flex items-center gap-1.5">
                                <span className="flex h-5 w-5 items-center justify-center rounded-full bg-[#138644] text-[10px] font-bold text-white">
                                  {rank}
                                </span>
                                <span className="rounded-md bg-[#E3F5E9] px-1.5 py-0.5 text-[10px] font-bold text-[#138644]">
                                  {iso}
                                </span>
                              </div>
                              <div className="text-xs font-medium text-[#334155] group-hover:text-[#0F172A] truncate max-w-full">
                                {isBusy ? "Signing in..." : acc.label}
                              </div>
                              <div className="text-sm font-extrabold text-[#0F172A] underline decoration-[#138644]/70 underline-offset-4">
                                {fleet}
                              </div>
                            </button>
                          );
                        })}
                      </div>
                    ) : (
                      <div
                        className={`grid grid-cols-2 sm:grid-cols-3 gap-2.5 ${
                          showAllStates ? "max-h-[260px] overflow-y-auto pr-1" : ""
                        }`}
                      >
                        {displayedStates.map((acc) => {
                          const iso = acc.iso_code || acc.state_code || "";
                          const isBusy = submitting === acc.username;
                          return (
                            <button
                              key={acc.username}
                              type="button"
                              disabled={submitting !== null}
                              onClick={() => void handleQuickSignIn(acc.username, acc.role)}
                              className={`group flex items-center gap-2.5 rounded-xl border px-3 py-2 text-left transition-all disabled:opacity-50 ${
                                isLight
                                  ? "border-[#DCE8E0] bg-white hover:border-[#138644] hover:bg-[#F4FBF6]"
                                  : "border-[#3D4C59]/80 bg-[#151B20]/75 hover:border-[#8CE07A]/70 hover:bg-[#1D2C20]/60"
                              }`}
                            >
                              <span
                                className={`shrink-0 flex h-7 w-8 items-center justify-center rounded-lg text-[10.5px] font-extrabold transition-colors ${
                                  isLight
                                    ? "bg-[#E3F5E9] text-[#138644] group-hover:bg-[#138644] group-hover:text-white"
                                    : "bg-[#1D2C20] text-[#8CE07A] group-hover:bg-[#8CE07A] group-hover:text-[#101519]"
                                }`}
                              >
                                {iso}
                              </span>
                              <span
                                className={`min-w-0 flex-1 text-xs font-medium truncate ${
                                  isLight
                                    ? "text-[#334155] group-hover:text-[#0F172A]"
                                    : "text-[#DCE4EC] group-hover:text-[#EEF2F6]"
                                }`}
                              >
                                {isBusy ? "Signing in..." : acc.label}
                              </span>
                            </button>
                          );
                        })}
                        {displayedStates.length === 0 && (
                          <div className={`col-span-full py-6 text-center text-xs ${isLight ? "text-[#475569]" : "text-[#9AA9B8]"}`}>
                            No state matches "{stateFilter}".
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                </div>
              ) : (
                <form onSubmit={handleSubmit} className="space-y-4 max-w-md py-2">
                  <div>
                    <label
                      className={`block text-xs font-semibold mb-1.5 ${
                        isLight ? "text-[#334155]" : "text-[#DCE4EC]"
                      }`}
                    >
                      Username
                    </label>
                    <input
                      type="text"
                      required
                      value={username}
                      onChange={(e) => setUsername(e.target.value)}
                      placeholder="e.g. state_mh, state_up, or central_mhi"
                      className={`w-full rounded-xl border px-3.5 py-2.5 text-sm focus:outline-none ${
                        isLight
                          ? "bg-white border-[#CBD5DE] text-[#0F172A] placeholder:text-[#94A3B8] focus:border-[#138644]"
                          : "bg-[#151B20]/90 border-[#3D4C59] text-[#EEF2F6] placeholder:text-[#9AA9B8]/60 focus:border-[#8CE07A]"
                      }`}
                    />
                  </div>

                  <div>
                    <label
                      className={`block text-xs font-semibold mb-1.5 ${
                        isLight ? "text-[#334155]" : "text-[#DCE4EC]"
                      }`}
                    >
                      Password
                    </label>
                    <input
                      type="password"
                      required
                      value={password}
                      onChange={(e) => setPassword(e.target.value)}
                      placeholder="Enter officer password"
                      className={`w-full rounded-xl border px-3.5 py-2.5 text-sm focus:outline-none ${
                        isLight
                          ? "bg-white border-[#CBD5DE] text-[#0F172A] placeholder:text-[#94A3B8] focus:border-[#138644]"
                          : "bg-[#151B20]/90 border-[#3D4C59] text-[#EEF2F6] placeholder:text-[#9AA9B8]/60 focus:border-[#8CE07A]"
                      }`}
                    />
                  </div>

                  <button
                    type="submit"
                    disabled={submitting !== null}
                    className={`w-full flex items-center justify-center gap-2 rounded-xl py-2.5 text-sm font-bold transition-colors disabled:opacity-50 ${
                      isLight
                        ? "bg-[#138644] text-white hover:bg-[#0F6E37]"
                        : "bg-[#8CE07A] text-[#101519] hover:bg-[#6ED484]"
                    }`}
                  >
                    <KeyRound className="h-4 w-4" />
                    <span>{submitting === "credentials" ? "Verifying session..." : "Sign In"}</span>
                  </button>
                </form>
              )}
            </section>
          </div>
        </div>
      </main>
    </div>
  );
};
