import { FIELD_INFO } from "../fields";
import { LabelInfo } from "./InfoTip";

/** ATTENTION block: the exact list of PDBs that will be dropped plus the type-DELETE confirmation. */
export default function DropConfirm({ pdbs, includeDatafiles = true, value, onChange, error }: {
  pdbs: { name: string; con_uid: string }[];
  includeDatafiles?: boolean;
  value: string;
  onChange: (v: string) => void;
  error?: string;
}) {
  return (
    <div className="danger-box" role="group" aria-label="Confirm drop">
      <p className="danger-title">⚠ ATTENTION: this permanently drops {pdbs.length} PDB(s)</p>
      {includeDatafiles ? (
        <p>
          Each PDB is closed and dropped <strong>INCLUDING DATAFILES</strong>: all of its datafiles are deleted, and
          every schema and all data in it is destroyed. <strong>This cannot be undone.</strong>
        </p>
      ) : (
        <p>
          Each PDB is closed and dropped with <strong>KEEP DATAFILES</strong>: it is removed from the CDB and its
          datafiles stay on disk. Oracle accepts this only for PDBs that were unplugged first (otherwise ORA-65179).
        </p>
      )}
      <div className="namelist mono small" tabIndex={0} aria-label="PDBs to drop">
        {pdbs.map((p) => (
          <span key={p.name} title={`CON_UID ${p.con_uid}`}>{p.name}</span>
        ))}
      </div>
      <div className={`field${error ? " has-error" : ""}`} style={{ maxWidth: "18rem" }}>
        <LabelInfo htmlFor="confirm-delete" label="Type DELETE to confirm" info={FIELD_INFO.confirm_delete} />
        <input id="confirm-delete" className="mono" value={value} autoComplete="off" spellCheck={false}
               onChange={(e) => onChange(e.target.value)} aria-invalid={!!error} />
        {error && <small className="field-error">{error}</small>}
      </div>
    </div>
  );
}
