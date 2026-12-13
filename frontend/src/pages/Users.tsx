import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api, ApiError, type AppUser, type AuthState, type Role, type UserList } from "../api/client";
import FormError from "../components/FormError";
import { FormField } from "../components/FormField";
import { LabelInfo } from "../components/InfoTip";
import { FIELD_INFO } from "../fields";
import { fmtTime } from "../components/states";
import { passwordProblems, usernameProblem } from "../users";

const ROLE_HELP: Record<Role, string> = {
  admin: "Everything, including managing users",
  operator: "Everything except managing users",
};

function errorText(e: unknown): string {
  if (e instanceof ApiError) {
    const fields = Object.values(e.errors);
    return fields.length ? fields.join("; ") : e.message;
  }
  return String(e);
}

function RoleBadge({ role }: { role: Role }) {
  return <span className={`badge role-${role}`} title={ROLE_HELP[role]}>{role === "admin" ? "Admin" : "Operator"}</span>;
}

function AddUser({ onDone }: { onDone: (list: UserList) => void }) {
  const [name, setName] = useState("");
  const [role, setRole] = useState<Role>("operator");
  const [pw, setPw] = useState("");
  const [repeat, setRepeat] = useState("");
  const [touched, setTouched] = useState(false);
  const create = useMutation({
    mutationFn: () => api.createUser(name.trim(), pw, role),
    onSuccess: (list) => {
      onDone(list);
      setName(""); setPw(""); setRepeat(""); setRole("operator"); setTouched(false);
    },
  });
  const problems = { username: usernameProblem(name.trim()) ?? undefined, ...passwordProblems(pw, repeat) };
  const invalid = Object.values(problems).some(Boolean);
  const shown: Partial<typeof problems> = touched ? problems : {};
  return (
    <form className="card" onSubmit={(e) => { e.preventDefault(); setTouched(true); if (!invalid) create.mutate(); }}>
      <div className="card-head"><h2>Add user</h2></div>
      <div className="fields">
        <FormField name="new-username" label="User name" value={name} onChange={setName} error={shown.username} info={FIELD_INFO.new_username}
                   autoComplete="off" />
        <div className="field">
          <LabelInfo htmlFor="new-role" label="Role" info={FIELD_INFO.role} />
          <select id="new-role" value={role} onChange={(e) => setRole(e.target.value as Role)}>
            <option value="operator">Operator</option>
            <option value="admin">Admin</option>
          </select>
          <small className="hint">{ROLE_HELP[role]}</small>
        </div>
        <FormField name="new-password" label="Password" type="password" value={pw} onChange={setPw}
                   error={shown.password} hint="At least 10 characters" autoComplete="new-password" info={FIELD_INFO.new_password} />
        <FormField name="new-repeat" label="Repeat password" type="password" value={repeat} onChange={setRepeat}
                   error={shown.repeat} autoComplete="new-password" info={FIELD_INFO.repeat_password} />
      </div>
      {create.isError && <FormError text={errorText(create.error)} />}
      <div className="actions" style={{ marginTop: 10 }}>
        <button type="submit" className="btn btn-primary" disabled={create.isPending}>Add user</button>
      </div>
    </form>
  );
}

type Open = { user: string; what: "password" | "delete" } | null;

function ResetPassword({ user, onDone, onCancel }: { user: string; onDone: (l: UserList) => void; onCancel: () => void }) {
  const [pw, setPw] = useState("");
  const [repeat, setRepeat] = useState("");
  const [touched, setTouched] = useState(false);
  const save = useMutation({ mutationFn: () => api.updateUser(user, { password: pw }), onSuccess: onDone });
  const problems = passwordProblems(pw, repeat);
  const shown: Partial<typeof problems> = touched ? problems : {};
  return (
    <form className="row-panel" onSubmit={(e) => {
      e.preventDefault(); setTouched(true);
      if (!problems.password && !problems.repeat) save.mutate();
    }}>
      <p className="small muted">New password for <strong>{user}</strong>. Their open sessions end.</p>
      <div className="fields">
        <FormField name={`reset-${user}`} label="New password" type="password" value={pw} onChange={setPw}
                   error={shown.password} autoComplete="new-password" info={FIELD_INFO.new_password} />
        <FormField name={`reset-${user}-repeat`} label="Repeat" type="password" value={repeat} onChange={setRepeat}
                   error={shown.repeat} autoComplete="new-password" info={FIELD_INFO.repeat_password} />
      </div>
      {save.isError && <FormError text={errorText(save.error)} />}
      <div className="actions">
        <button type="submit" className="btn btn-primary" disabled={save.isPending}>Set password</button>
        <button type="button" className="btn" onClick={onCancel}>Cancel</button>
      </div>
    </form>
  );
}

function DeleteUser({ user, onDone, onCancel }: { user: string; onDone: (l: UserList) => void; onCancel: () => void }) {
  const [typed, setTyped] = useState("");
  const del = useMutation({ mutationFn: () => api.deleteUser(user), onSuccess: onDone });
  return (
    <form className="row-panel danger-box" onSubmit={(e) => { e.preventDefault(); if (typed === user) del.mutate(); }}>
      <p><strong>Delete the login {user}?</strong> They are signed out at once. Their runs and audit entries stay.</p>
      <div className="field" style={{ maxWidth: "18rem" }}>
        <LabelInfo htmlFor={`del-${user}`} label="Type the user name to confirm" info={FIELD_INFO.delete_user_confirm} />
        <input id={`del-${user}`} className="mono" value={typed} autoComplete="off" spellCheck={false}
               onChange={(e) => setTyped(e.target.value)} />
      </div>
      {del.isError && <FormError text={errorText(del.error)} />}
      <div className="actions">
        <button type="submit" className="btn btn-danger-solid" disabled={typed !== user || del.isPending}>Delete login</button>
        <button type="button" className="btn" onClick={onCancel}>Cancel</button>
      </div>
    </form>
  );
}

function UserRow({ u, admins, open, setOpen, onDone }: {
  u: AppUser; admins: number; open: Open; setOpen: (o: Open) => void; onDone: (l: UserList, msg: string) => void;
}) {
  const lastAdmin = u.role === "admin" && admins <= 1;
  const toggle = useMutation({
    mutationFn: () => api.updateUser(u.username, { role: u.role === "admin" ? "operator" : "admin" }),
    onSuccess: (l) => onDone(l, `${u.username} is now ${u.role === "admin" ? "an operator" : "an admin"}.`),
  });
  const deleteWhy = u.me ? "You cannot delete your own login" : lastAdmin ? "The last admin cannot be deleted" : "";
  const demoteWhy = lastAdmin ? "Make another user admin first" : "";
  const isOpen = open?.user === u.username ? open.what : null;
  return (
    <>
      <tr>
        <td><strong>{u.username}</strong>{u.me && <span className="muted"> (you)</span>}</td>
        <td><RoleBadge role={u.role} /></td>
        <td className="small hide-narrow">{fmtTime(u.created_at)}</td>
        <td className="small hide-narrow">{fmtTime(u.updated_at)}</td>
        <td>
          <div className="actions row-actions">
            <button className="btn btn-sm" onClick={() => setOpen(isOpen === "password" ? null : { user: u.username, what: "password" })}>
              Reset password
            </button>
            <button className="btn btn-sm" disabled={!!(u.role === "admin" && demoteWhy) || toggle.isPending}
                    title={u.role === "admin" ? demoteWhy || "Can no longer manage users" : "Can also manage users"}
                    onClick={() => toggle.mutate()}>
              {u.role === "admin" ? "Make operator" : "Make admin"}
            </button>
            <button className="btn btn-sm btn-danger" disabled={!!deleteWhy} title={deleteWhy || `Delete ${u.username}`}
                    onClick={() => setOpen(isOpen === "delete" ? null : { user: u.username, what: "delete" })}>
              Delete
            </button>
          </div>
          {toggle.isError && <FormError text={errorText(toggle.error)} />}
        </td>
      </tr>
      {isOpen && (
        <tr className="row-panel-row">
          <td colSpan={5}>
            {isOpen === "password"
              ? <ResetPassword user={u.username} onDone={(l) => onDone(l, `New password set for ${u.username}.`)}
                               onCancel={() => setOpen(null)} />
              : <DeleteUser user={u.username} onDone={(l) => onDone(l, `Deleted ${u.username}.`)}
                            onCancel={() => setOpen(null)} />}
          </td>
        </tr>
      )}
    </>
  );
}

export default function Users({ auth }: { auth: AuthState | undefined }) {
  const qc = useQueryClient();
  const allowed = !auth?.auth_enabled || auth.role === "admin";
  const list = useQuery({ queryKey: ["users"], queryFn: api.users, enabled: allowed });
  const [open, setOpen] = useState<Open>(null);
  const [note, setNote] = useState("");
  if (!allowed) {
    return (
      <>
        <div className="page-head"><h1>Users</h1></div>
        <div className="card"><p>Only admins can manage users. Ask an admin to add a login or reset a password.</p></div>
      </>
    );
  }
  const done = (msg: string) => (l: UserList) => {
    qc.setQueryData(["users"], l);
    void qc.invalidateQueries({ queryKey: ["auth"] });
    setOpen(null);
    setNote(msg);
  };
  const data = list.data;
  return (
    <>
      <div className="page-head">
        <h1>Users</h1>
        {data && <span className="muted small">{data.users.length} login(s), {data.admins} admin(s)</span>}
      </div>
      {!auth?.auth_enabled && (
        <div className="card note-card">
          <p className="small">
            Login is off: this server only listens on localhost, so nobody signs in. The logins below are used once
            direct access (<code>ORCH_HOST</code>) or <code>ORCH_AUTH=on</code> is turned on.
          </p>
        </div>
      )}
      {note && <div className="ok-box" role="status">{note}</div>}
      <div className="card">
        <div className="card-head">
          <h2>Logins</h2>
          <span className="sub">Admins manage users. Operators do everything else: create PDBs, load SOE, run workloads.</span>
        </div>
        {list.isError && <FormError text={errorText(list.error)} />}
        {data && data.users.length === 0 && <p className="muted">No logins yet. Add the first one below; it should be an admin.</p>}
        {data && data.users.length > 0 && (
          <div className="scroll">
            <table className="grid-table users-table">
              <thead>
                <tr><th>User</th><th>Role</th><th className="hide-narrow">Created</th><th className="hide-narrow">Last changed</th><th>Actions</th></tr>
              </thead>
              <tbody>
                {data.users.map((u) => (
                  <UserRow key={u.username} u={u} admins={data.admins} open={open} setOpen={(o) => { setOpen(o); setNote(""); }}
                           onDone={(l, msg) => done(msg)(l)} />
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
      <AddUser onDone={(l) => { const added = l.users.map((u) => u.username).filter((n) => !data?.users.some((d) => d.username === n));
        done(added.length ? `Added ${added.join(", ")}. They can sign in now.` : "Saved.")(l); }} />
      <p className="muted small">
        On the server, <code>python -m app set-password --user NAME --role admin</code> does the same, for when no admin
        can sign in.
      </p>
    </>
  );
}
