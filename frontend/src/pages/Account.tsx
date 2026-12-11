import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { api, ApiError, type AuthState } from "../api/client";
import FormError from "../components/FormError";
import { FormField } from "../components/FormField";
import { FIELD_INFO } from "../fields";
import { passwordProblems } from "../users";

/** Change my own password. */
export default function Account({ auth }: { auth: AuthState | undefined }) {
  const [current, setCurrent] = useState("");
  const [pw, setPw] = useState("");
  const [repeat, setRepeat] = useState("");
  const [touched, setTouched] = useState(false);
  const [done, setDone] = useState("");
  const save = useMutation({
    mutationFn: () => api.changePassword(current, pw),
    onSuccess: (r) => {
      setCurrent(""); setPw(""); setRepeat(""); setTouched(false);
      setDone(r.other_sessions_ended
        ? `Password changed. ${r.other_sessions_ended} other session(s) were signed out.`
        : "Password changed.");
    },
  });
  if (!auth?.auth_enabled || !auth.user) {
    return (
      <>
        <div className="page-head"><h1>Change password</h1></div>
        <div className="card"><p>Login is off on this server (localhost only), so there is no password to change.</p></div>
      </>
    );
  }
  const problems = { ...passwordProblems(pw, repeat), current: current ? undefined : "required" };
  const invalid = Object.values(problems).some(Boolean);
  const shown: Partial<typeof problems> = touched ? problems : {};
  const err = save.error instanceof ApiError
    ? (Object.values(save.error.errors).join("; ") || save.error.message) : save.error ? String(save.error) : "";
  return (
    <>
      <div className="page-head">
        <h1>Change password</h1>
        <span className="muted small">Signed in as <strong>{auth.user}</strong> ({auth.role})</span>
      </div>
      <form className="card" style={{ maxWidth: "34rem" }}
            onSubmit={(e) => { e.preventDefault(); setTouched(true); setDone(""); if (!invalid) save.mutate(); }}>
        <input type="text" name="username" autoComplete="username" value={auth.user} readOnly hidden />
        <div className="fields" style={{ gridTemplateColumns: "1fr" }}>
          <FormField name="current-password" label="Current password" type="password" value={current}
                     onChange={setCurrent} error={shown.current} autoComplete="current-password" info={FIELD_INFO.current_password} />
          <FormField name="account-new" label="New password" type="password" value={pw} onChange={setPw}
                     error={shown.password} hint="At least 10 characters" autoComplete="new-password" info={FIELD_INFO.new_password} />
          <FormField name="account-repeat" label="Repeat new password" type="password" value={repeat}
                     onChange={setRepeat} error={shown.repeat} autoComplete="new-password" info={FIELD_INFO.repeat_password} />
        </div>
        {err && <FormError text={err} />}
        {done && <div className="ok-box" role="status">{done}</div>}
        <div className="actions" style={{ marginTop: 10 }}>
          <button type="submit" className="btn btn-primary" disabled={save.isPending}>Change password</button>
        </div>
        <p className="muted small">Your other open sessions are signed out; this one stays.</p>
      </form>
    </>
  );
}
