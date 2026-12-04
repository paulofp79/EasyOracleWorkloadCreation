/** Login rules, the same as backend/app/auth.py (check_username, check_new_password). */
export const MIN_PASSWORD = 10;
const RE_USER = /^[A-Za-z][A-Za-z0-9._-]{0,31}$/;

export function usernameProblem(name: string): string | null {
  if (!name) return "required";
  return RE_USER.test(name) ? null : "starts with a letter; letters, digits, '.', '_' or '-' (max 32)";
}

/** Problems with a new password and its repeat, keyed like the form fields. */
export function passwordProblems(pw: string, repeat: string): { password?: string; repeat?: string } {
  const out: { password?: string; repeat?: string } = {};
  if (pw.length < MIN_PASSWORD) out.password = `at least ${MIN_PASSWORD} characters`;
  else if ([...pw].some((c) => c.charCodeAt(0) < 32)) out.password = "control characters are not allowed";
  if (repeat !== pw) out.repeat = "the passwords differ";
  return out;
}
