"use client";

import React, { useEffect, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import { Eye, EyeOff, LogIn, LogOut, Mail, ShieldCheck, UserPlus, X } from "lucide-react";
import { useApp } from "@/lib/app-context";
import { cn } from "@/lib/utils";

export function AuthModal() {
  const {
    authUser,
    authModalOpen,
    authModalTab,
    setAuthModalTab,
    closeAuthModal,
    loginUser,
    registerUser,
    logoutUser,
  } = useApp();

  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [roleTitle, setRoleTitle] = useState("");
  const [company, setCompany] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!authModalOpen) return;
    setError(null);
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") closeAuthModal();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [authModalOpen, authModalTab, closeAuthModal]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (busy) return;
    setError(null);

    const cleanEmail = email.trim();
    if (!cleanEmail) {
      setError(authModalTab === "login" ? "Please enter your username or email address." : "Please enter a valid email address.");
      return;
    }
    if (authModalTab === "register" && !cleanEmail.includes("@")) {
      setError("Please enter a valid email address.");
      return;
    }

    if (authModalTab === "register") {
      if (fullName.trim().length < 2) {
        setError("Please enter your full name.");
        return;
      }
      if (password.length < 6) {
        setError("Password must be at least 6 characters.");
        return;
      }
      if (password !== confirmPassword) {
        setError("Passwords do not match.");
        return;
      }
      setBusy(true);
      try {
        await registerUser({
          full_name: fullName.trim(),
          email: cleanEmail,
          password,
          role_title: roleTitle.trim(),
          company: company.trim(),
        });
        setPassword("");
        setConfirmPassword("");
      } catch (err: any) {
        setError(err?.message || "Registration failed.");
      } finally {
        setBusy(false);
      }
      return;
    }

    if (!password) {
      setError("Please enter your password.");
      return;
    }
    setBusy(true);
    try {
      await loginUser(cleanEmail, password);
      setPassword("");
    } catch (err: any) {
      setError(err?.message || "Sign in failed.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <AnimatePresence>
      {authModalOpen && (
        <>
          <motion.div
            key="auth-backdrop"
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            onClick={closeAuthModal}
            className="fixed inset-0 z-50 bg-navy-deep/50 backdrop-blur-[3px]"
            aria-hidden="true"
          />

          <div
            className="fixed inset-0 z-50 flex items-center justify-center p-4 pointer-events-none"
            role="dialog"
            aria-modal="true"
            aria-label={authUser ? "Account details" : "User login and registration"}
            data-testid="auth-modal"
          >
            <motion.div
              key="auth-card"
              initial={{ opacity: 0, scale: 0.96, y: 10 }}
              animate={{ opacity: 1, scale: 1, y: 0 }}
              exit={{ opacity: 0, scale: 0.96, y: 8 }}
              transition={{ duration: 0.18, ease: [0.2, 0, 0, 1] }}
              onClick={(e) => e.stopPropagation()}
              className="pointer-events-auto w-full max-w-md overflow-hidden rounded-card border border-sand bg-paper shadow-elevated"
            >
              {/* Architectural Navy Header */}
              <div className="bg-navy px-5 py-4 text-white flex items-center justify-between gap-3">
                <div className="flex items-center gap-2.5 min-w-0">
                  <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-control border border-gold/40 bg-navy-deep text-gold">
                    <ShieldCheck className="h-4 w-4" />
                  </span>
                  <div className="min-w-0">
                    <p className="font-mono text-[10px] uppercase tracking-widest text-gold">
                      Amber Computer · Project Alpha
                    </p>
                    <h2 className="truncate font-heading text-base font-bold text-white">
                      {authUser
                        ? "Signed In Account"
                        : authModalTab === "login"
                        ? "Sign In to Workspace"
                        : "Create Your Account"}
                    </h2>
                  </div>
                </div>
                <button
                  type="button"
                  onClick={closeAuthModal}
                  aria-label="Close login modal"
                  className="flex h-8 w-8 shrink-0 items-center justify-center rounded-control text-beige/80 hover:bg-white/10 hover:text-white cursor-pointer"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>
              <div className="h-[2px] w-full bg-gold" />

              {authUser ? (
                <div className="p-5 space-y-4">
                  <div className="rounded-control border border-sand bg-beige/55 p-3.5 space-y-1.5">
                    <p className="text-sm font-semibold text-navy">{authUser.full_name}</p>
                    <p className="flex items-center gap-1.5 text-xs text-ink-muted font-mono">
                      <Mail className="h-3.5 w-3.5 text-gold-ink" />
                      <span>{authUser.email}</span>
                    </p>
                    {(authUser.role_title || authUser.company) && (
                      <p className="text-xs text-ink pt-0.5">
                        {[authUser.role_title, authUser.company].filter(Boolean).join(" · ")}
                      </p>
                    )}
                  </div>
                  <div className="flex items-center justify-end gap-2">
                    <button
                      type="button"
                      onClick={closeAuthModal}
                      className="btn-secondary px-4 py-2 text-xs cursor-pointer"
                    >
                      Close
                    </button>
                    <button
                      type="button"
                      onClick={() => void logoutUser()}
                      className="btn-primary px-4 py-2 text-xs cursor-pointer"
                    >
                      <LogOut className="h-3.5 w-3.5" />
                      <span>Sign Out</span>
                    </button>
                  </div>
                </div>
              ) : (
                <div className="p-5 space-y-4">
                  {/* Login / Register Switcher */}
                  <div
                    role="tablist"
                    aria-label="Authentication mode"
                    className="grid grid-cols-2 rounded-control border border-sand bg-beige p-1 text-xs"
                  >
                    <button
                      type="button"
                      role="tab"
                      aria-selected={authModalTab === "login"}
                      onClick={() => {
                        setAuthModalTab("login");
                        setError(null);
                      }}
                      className={cn(
                        "inline-flex items-center justify-center gap-1.5 rounded px-3 py-1.5 font-semibold transition-colors cursor-pointer",
                        authModalTab === "login"
                          ? "bg-navy text-white shadow-soft"
                          : "text-ink-muted hover:text-navy"
                      )}
                    >
                      <LogIn className="h-3.5 w-3.5" />
                      <span>Login</span>
                    </button>
                    <button
                      type="button"
                      role="tab"
                      aria-selected={authModalTab === "register"}
                      onClick={() => {
                        setAuthModalTab("register");
                        setError(null);
                      }}
                      className={cn(
                        "inline-flex items-center justify-center gap-1.5 rounded px-3 py-1.5 font-semibold transition-colors cursor-pointer",
                        authModalTab === "register"
                          ? "bg-navy text-white shadow-soft"
                          : "text-ink-muted hover:text-navy"
                      )}
                    >
                      <UserPlus className="h-3.5 w-3.5" />
                      <span>Register</span>
                    </button>
                  </div>

                  {error && (
                    <div
                      role="alert"
                      className="rounded-control border border-status-risk/35 bg-status-risk-bg px-3 py-2 text-xs text-status-risk"
                    >
                      {error}
                    </div>
                  )}

                  <form onSubmit={(e) => void handleSubmit(e)} className="space-y-3">
                    {authModalTab === "register" && (
                      <div>
                        <label className="mb-1 block text-xs font-medium text-navy" htmlFor="auth-full-name">
                          Full Name
                        </label>
                        <input
                          id="auth-full-name"
                          type="text"
                          required
                          value={fullName}
                          onChange={(e) => setFullName(e.target.value)}
                          placeholder="e.g. Hariharan S."
                          className="w-full rounded-control border border-sand bg-white px-3 py-2 text-sm text-ink placeholder:text-ink-muted focus:border-navy focus:outline-none"
                        />
                      </div>
                    )}

                    <div>
                      <label className="mb-1 block text-xs font-medium text-navy" htmlFor="auth-email">
                        {authModalTab === "login" ? "Username or Work Email" : "Work Email"}
                      </label>
                      <input
                        id="auth-email"
                        type={authModalTab === "login" ? "text" : "email"}
                        required
                        value={email}
                        onChange={(e) => setEmail(e.target.value)}
                        placeholder={authModalTab === "login" ? "ProjectManager or coordinator@carebridge.com" : "you@company.com"}
                        className="w-full rounded-control border border-sand bg-white px-3 py-2 text-sm text-ink placeholder:text-ink-muted focus:border-navy focus:outline-none"
                      />
                    </div>

                    {authModalTab === "register" && (
                      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                        <div>
                          <label className="mb-1 block text-xs font-medium text-navy" htmlFor="auth-role">
                            Role (Optional)
                          </label>
                          <input
                            id="auth-role"
                            type="text"
                            value={roleTitle}
                            onChange={(e) => setRoleTitle(e.target.value)}
                            placeholder="Project Manager"
                            className="w-full rounded-control border border-sand bg-white px-3 py-2 text-sm text-ink placeholder:text-ink-muted focus:border-navy focus:outline-none"
                          />
                        </div>
                        <div>
                          <label className="mb-1 block text-xs font-medium text-navy" htmlFor="auth-company">
                            Company (Optional)
                          </label>
                          <input
                            id="auth-company"
                            type="text"
                            value={company}
                            onChange={(e) => setCompany(e.target.value)}
                            placeholder="Alpha Builders"
                            className="w-full rounded-control border border-sand bg-white px-3 py-2 text-sm text-ink placeholder:text-ink-muted focus:border-navy focus:outline-none"
                          />
                        </div>
                      </div>
                    )}

                    <div>
                      <label className="mb-1 block text-xs font-medium text-navy" htmlFor="auth-password">
                        Password
                      </label>
                      <div className="relative">
                        <input
                          id="auth-password"
                          type={showPassword ? "text" : "password"}
                          required
                          value={password}
                          onChange={(e) => setPassword(e.target.value)}
                          placeholder={authModalTab === "register" ? "At least 6 characters" : "Enter your password"}
                          className="w-full rounded-control border border-sand bg-white px-3 py-2 pr-10 text-sm text-ink placeholder:text-ink-muted focus:border-navy focus:outline-none"
                        />
                        <button
                          type="button"
                          onClick={() => setShowPassword((v) => !v)}
                          aria-label={showPassword ? "Hide password" : "Show password"}
                          className="absolute right-2.5 top-1/2 -translate-y-1/2 text-ink-muted hover:text-navy cursor-pointer"
                        >
                          {showPassword ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                        </button>
                      </div>
                    </div>

                    {authModalTab === "register" && (
                      <div>
                        <label className="mb-1 block text-xs font-medium text-navy" htmlFor="auth-confirm-password">
                          Confirm Password
                        </label>
                        <input
                          id="auth-confirm-password"
                          type={showPassword ? "text" : "password"}
                          required
                          value={confirmPassword}
                          onChange={(e) => setConfirmPassword(e.target.value)}
                          placeholder="Re-enter password"
                          className="w-full rounded-control border border-sand bg-white px-3 py-2 text-sm text-ink placeholder:text-ink-muted focus:border-navy focus:outline-none"
                        />
                      </div>
                    )}

                    <button
                      type="submit"
                      disabled={busy}
                      data-testid="auth-submit-btn"
                      className="btn-primary w-full py-2.5 text-sm cursor-pointer"
                    >
                      {authModalTab === "login" ? (
                        <>
                          <LogIn className="h-4 w-4" />
                          <span>{busy ? "Signing In..." : "Sign In"}</span>
                        </>
                      ) : (
                        <>
                          <UserPlus className="h-4 w-4" />
                          <span>{busy ? "Creating Account..." : "Create Account"}</span>
                        </>
                      )}
                    </button>
                  </form>

                  {authModalTab === "login" && (
                    <div className="rounded-control border border-sand bg-beige/65 px-3 py-2.5 flex items-center justify-between gap-2 text-xs">
                      <div className="min-w-0">
                        <p className="font-semibold text-navy">Evaluator Demo Account</p>
                        <p className="font-mono text-[11px] text-ink-muted truncate">
                          User: <span className="text-ink font-medium">ProjectManager</span> · Pass:{" "}
                          <span className="text-ink font-medium">CoordinatorPass123!</span>
                        </p>
                      </div>
                      <button
                        type="button"
                        onClick={() => {
                          setEmail("ProjectManager");
                          setPassword("CoordinatorPass123!");
                          setError(null);
                        }}
                        className="shrink-0 rounded border border-navy/25 bg-white px-2.5 py-1 text-[11px] font-semibold text-navy hover:bg-beige cursor-pointer"
                      >
                        Auto-fill
                      </button>
                    </div>
                  )}

                  <p className="text-center text-xs text-ink-muted">
                    {authModalTab === "login" ? (
                      <>
                        New user?{" "}
                        <button
                          type="button"
                          onClick={() => {
                            setAuthModalTab("register");
                            setError(null);
                          }}
                          className="font-semibold text-navy underline-offset-2 hover:underline cursor-pointer"
                        >
                          Create an account
                        </button>
                      </>
                    ) : (
                      <>
                        Already have an account?{" "}
                        <button
                          type="button"
                          onClick={() => {
                            setAuthModalTab("login");
                            setError(null);
                          }}
                          className="font-semibold text-navy underline-offset-2 hover:underline cursor-pointer"
                        >
                          Sign in
                        </button>
                      </>
                    )}
                  </p>
                </div>
              )}
            </motion.div>
          </div>
        </>
      )}
    </AnimatePresence>
  );
}
