import React, { useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { ArrowLeft, ChevronDown, ChevronUp, KeyRound, ShieldCheck, Zap } from "lucide-react";
import { useAuth } from "../AuthContext";
import { ThemeToggle } from "../components/ThemeToggle";

export const LoginPage: React.FC = () => {
  const { login, demoMode, demoAccounts } = useAuth();
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const nextPath = searchParams.get("next");

  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [demoOpen, setDemoOpen] = useState(true);

  const routeAfterLogin = (role: string, isoCode?: string | null, rawCode?: string | null) => {
    if (role === "CENTRAL_OFFICER") {
      navigate(nextPath?.startsWith("/?console") ? nextPath : "/?console=inbox");
      return;
    }
    const targetCode = isoCode || rawCode || "";
    navigate(nextPath && nextPath.startsWith("/state/") ? `/state/${targetCode}` : `/state/${targetCode}`);
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      const u = await login(username, password);
      routeAfterLogin(u.role, u.iso_code, u.state_code);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Sign-in failed");
    } finally {
      setSubmitting(false);
    }
  };

  const handleDemoQuickSignIn = async (acctUsername: string, role: string) => {
    setError(null);
    setSubmitting(true);
    const pw = role === "CENTRAL_OFFICER" ? "VidyutCentral@2026" : "VidyutState@2026";
    try {
      const u = await login(acctUsername, pw);
      routeAfterLogin(u.role, u.iso_code, u.state_code);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Demo login failed");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="min-h-screen bg-graphite text-ivory flex flex-col items-center justify-center p-4">
      <div className="w-full max-w-md space-y-4">
        <div className="flex items-center justify-between">
          <Link
            to="/"
            className="inline-flex items-center gap-1.5 text-xs text-stone hover:text-gold-text transition-colors"
          >
            <ArrowLeft className="h-3.5 w-3.5" />
            <span>Back to EV Control Room</span>
          </Link>
          <ThemeToggle />
        </div>

        <div className="bg-rail border border-ash rounded overflow-hidden divide-y divide-ash/70 shadow-2xl">
          <div className="px-6 py-5 flex items-center gap-3">
            <span className="flex h-10 w-10 items-center justify-center rounded bg-tint-gold border border-champagne/50 text-gold-text shrink-0">
              <Zap className="h-5 w-5" />
            </span>
            <div>
              <h1 className="text-lg font-bold tracking-tight text-ivory">Officer Sign In</h1>
              <p className="text-xs text-stone">
                Seeded Nodal Officer & Central Ministry accounts (no self-registration)
              </p>
            </div>
          </div>

          <form onSubmit={handleSubmit} className="p-6 space-y-3.5">
            <div>
              <label className="block text-xs font-medium text-stone mb-1">Username</label>
              <input
                type="text"
                required
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                placeholder="e.g. state_mh or central_mhi"
                className="w-full rounded bg-graphite border border-ash px-3 py-2 text-sm text-ivory placeholder:text-stone/60 focus:border-champagne focus:outline-none"
              />
            </div>

            <div>
              <label className="block text-xs font-medium text-stone mb-1">Password</label>
              <input
                type="password"
                required
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="Enter password"
                className="w-full rounded bg-graphite border border-ash px-3 py-2 text-sm text-ivory placeholder:text-stone/60 focus:border-champagne focus:outline-none"
              />
            </div>

            {error && (
              <div className="border-l-[3px] border-l-dusty-coral bg-tint-coral px-3 py-2 text-xs text-dusty-coral">
                {error}
              </div>
            )}

            <button
              type="submit"
              disabled={submitting}
              className="w-full flex items-center justify-center gap-2 rounded bg-champagne py-2.5 text-sm font-semibold text-[#0E1418] hover:bg-ivory hover:text-graphite transition-colors disabled:opacity-50"
            >
              <KeyRound className="h-4 w-4" />
              <span>{submitting ? "Verifying session..." : "Sign in"}</span>
            </button>
          </form>

          {/* Collapsible Demo Accounts Section (Demo Mode only) */}
          {demoMode && demoAccounts.length > 0 && (
            <div>
              <button
                type="button"
                onClick={() => setDemoOpen((o) => !o)}
                className="flex w-full items-center justify-between px-6 py-3 text-xs font-semibold text-ivory hover:bg-charcoal transition-colors"
              >
                <span className="flex items-center gap-2">
                  <ShieldCheck className="h-4 w-4 text-gold-text" />
                  <span>Demo Accounts (Quick Persona Switch)</span>
                </span>
                {demoOpen ? <ChevronUp className="h-4 w-4 text-stone" /> : <ChevronDown className="h-4 w-4 text-stone" />}
              </button>

              {demoOpen && (
                <div className="border-t border-ash/70 divide-y divide-ash/60 bg-graphite">
                  {demoAccounts.map((acc) => (
                    <button
                      key={acc.username}
                      type="button"
                      disabled={submitting}
                      onClick={() => void handleDemoQuickSignIn(acc.username, acc.role)}
                      className="flex w-full items-center justify-between px-6 py-2.5 text-left hover:bg-charcoal transition-colors"
                    >
                      <div>
                        <div className="text-xs font-semibold text-ivory">{acc.label}</div>
                        <div className="text-[11px] text-stone">{acc.hint}</div>
                      </div>
                      <span className="text-[10px] font-mono text-gold-text shrink-0">
                        {acc.username} →
                      </span>
                    </button>
                  ))}
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
