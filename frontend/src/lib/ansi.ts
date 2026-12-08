/** ESC[..m colour codes, and the same codes when the ESC byte was lost (as charbench logs show in a browser). */
const ANSI = /\x1b\[[0-9;?]*[A-Za-z]|\[[0-9;]*m/g;

export function stripAnsi(text: string): string {
  return text.replace(ANSI, "");
}
