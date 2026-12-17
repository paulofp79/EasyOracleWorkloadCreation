// Labels, grouping and hints for profile parameters (PROJECT_CONTEXT §5).
export interface FieldUi {
  label: string;
  group: string;
  hint?: string;
  unit?: string;
}

export const FIELD_UI: Record<string, FieldUi> = {
  prefix: { label: "PDB prefix", group: "Common", hint: "Names are PREFIX_001 … PREFIX_999" },
  scan_host: { label: "SCAN host", group: "Connection" },
  scan_port: { label: "SCAN port", group: "Connection" },
  service_suffix: { label: "Service suffix", group: "Connection", hint: "Appended to the lower-case PDB name, e.g. .us.oracle.com" },
  schema_prefix: { label: "Schema prefix", group: "Common",
    hint: "Default Swingbench schema: empty = SOE, BATCH1 = BATCH1_SOE (Load SOE, checks and workload)" },
  cdb_connect: { label: "CDB connection (SYSDBA)", group: "Connection", hint: "Remote: this app runs on a separate server" },
  cdb_service: { label: "CDB root service", group: "Connection", hint: "Remote mode: service of CDB$ROOT, e.g. cdb1.us.oracle.com" },
  rac_cdb: { label: "RAC CDB", group: "Create", hint: "OPEN/CLOSE … INSTANCES=ALL; off = OPEN + SAVE STATE" },
  create_first: { label: "First", group: "Create" },
  create_last: { label: "Last", group: "Create" },
  create_parallel: { label: "PDBs at the same time", group: "Create", hint: "Default for Create PDBs (1 = one after another)" },
  load_first: { label: "First", group: "Load SOE" },
  load_last: { label: "Last", group: "Load SOE" },
  scale: { label: "Scale", group: "Load SOE" },
  threads: { label: "Threads (-tc)", group: "Load SOE" },
  tablespace: { label: "Tablespace (-ts)", group: "Load SOE" },
  parallel: { label: "Parallel loads", group: "Load SOE", hint: "Default for Load SOE: PDBs loading at the same time (1 = one after another)" },
  keep_going: { label: "Keep going after a failure", group: "Load SOE" },
  oewizard_path: { label: "oewizard path", group: "Load SOE" },
  sbutil_path: { label: "sbutil path", group: "Increase SOE" },
  sbutil_dup: { label: "Duplicate (-dup)", group: "Increase SOE", hint: "Times the data is duplicated" },
  sbutil_parallel: { label: "sbutil parallel (-parallel)", group: "Increase SOE", hint: "Degree of parallelism inside one sbutil" },
  grow_parallel: { label: "Schemas at the same time", group: "Increase SOE", hint: "sbutil processes running at once (1 = one after another)" },
  check_timeout: { label: "Timeout", group: "Connection check", unit: "s" },
  check_parallel: { label: "Parallel checks", group: "Connection check" },
  skip_unreachable: { label: "Skip unreachable PDBs", group: "Connection check", hint: "Off = any failed check aborts the workload" },
  workload_first: { label: "First", group: "Workload" },
  workload_last: { label: "Last", group: "Workload" },
  users: { label: "Users per PDB (-uc)", group: "Workload" },
  runtime: { label: "Runtime (-rt)", group: "Workload", hint: "HH:MM" },
  charbench_path: { label: "charbench path", group: "Workload" },
  benchmark: { label: "Workload", group: "Workload", hint: "Default Swingbench workload on Run workload and Check connections" },
  config_xml: { label: "Order Entry config XML (-c)", group: "Workload", hint: "The other workloads use the XML of the same name in this directory" },
  disable_txns: { label: "Order Entry disabled transactions (-di)", group: "Workload", hint: "Empty = none" },
  stress_config_xml: { label: "Stress Test config XML (-c)", group: "Workload" },
  stress_disable_txns: { label: "Stress Test disabled transactions (-di)", group: "Workload", hint: "Names from the XML: I,S,U,D; empty = none" },
  start_delay: { label: "Start delay", group: "Workload", unit: "s", hint: "Pause between launches" },
  workload_user: { label: "Run as user", group: "Workload", hint: "Empty = the schema owner (SOE); e.g. SOE_APP" },
  log_dir: { label: "Log / run directory", group: "Storage" },
};

export const GROUPS = ["Common", "Connection", "Create", "Load SOE", "Increase SOE", "Connection check", "Workload", "Storage"];

// Plain-language explanations shown by the "i" button beside each field (components/InfoTip).
// Profile parameters use their profile name; form-only fields (passwords, choices) have their own key.
const rangeFirst = (what: string) =>
  `Number of the first PDB in the range ${what} (1 to 999). With prefix PDBPP, 1 means PDBPP_001.`;
const rangeLast = (what: string) =>
  `Number of the last PDB in the range ${what} (1 to 999), included. First 1 and last 250 cover PDBPP_001 to PDBPP_250.`;
const KEEP_GOING = "What happens when one PDB (or schema) fails. Ticked: the others still go ahead. "
  + "Unticked: the ones already running finish, but no new ones start, so you can look at the failure first.";

export const FIELD_INFO: Record<string, string> = {
  allow_sparse: "Before sbutil runs, each schema's customer IDs are checked. sbutil -dup copies the customers "
    + "with all their gaps, and New Order then fails with ORA-01403 every time it picks a missing ID. "
    + "Unticked: a schema where more than 5% of the ID range has no customer is not increased (reload it instead). "
    + "Ticked: it is increased anyway and the warning is only logged.",
  // profile parameters
  prefix: "Start of every PDB name. The app adds an underscore and a 3-digit number, so prefix PDBPP and "
    + "number 7 give PDBPP_007. Letters, digits and underscore, starting with a letter, at most 26 characters; "
    + "stored in upper case.",
  schema_prefix: "Which Swingbench schema user to work with. Leave it empty for the standard SOE user. Enter a "
    + "prefix such as BATCH1 to use the user BATCH1_SOE instead, so one PDB can hold several separate SOE schemas.",
  create_first: rangeFirst("used by default on Create PDBs and Drop PDBs"),
  create_last: rangeLast("used by default on Create PDBs and Drop PDBs"),
  load_first: rangeFirst("used by default on Load SOE and Increase SOE"),
  load_last: rangeLast("used by default on Load SOE and Increase SOE"),
  workload_first: rangeFirst("used by default on Check connections and Run workload"),
  workload_last: rangeLast("used by default on Check connections and Run workload"),
  scan_host: "Host name of the cluster's SCAN listener (or the listener host of a single-instance database). "
    + "Every PDB connection goes to //SCAN host:port/PDB service, and so does the SYSDBA connection in Remote mode.",
  scan_port: "Port of the listener on the SCAN host, usually 1521.",
  service_suffix: "Text added after the lower-case PDB name to make its service name. Empty: PDBPP_001 is reached "
    + "as service pdbpp_001. With .us.oracle.com it becomes pdbpp_001.us.oracle.com. Match what the listener "
    + "shows (lsnrctl services).",
  cdb_connect: "How the app logs in to the CDB as SYSDBA. Local: the app runs on a database node and uses "
    + "sqlplus / as sysdba. Remote: the app runs on a separate server and logs in as SYS over the network "
    + "(SCAN host, port and CDB root service); you enter the SYS password once per browser session.",
  cdb_service: "Remote mode only: the service name of the CDB root (CDB$ROOT) used for the SYSDBA login, "
    + "e.g. cdb1.us.oracle.com. Not used in Local mode.",
  rac_cdb: "Tick when the CDB is a RAC database: PDBs are opened with OPEN INSTANCES=ALL and closed with "
    + "CLOSE IMMEDIATE INSTANCES=ALL. Untick for a single-instance CDB: each new PDB is opened and SAVE STATE "
    + "makes it reopen after a restart. The Environment page warns if this does not match the database.",
  scale: "Size of the SOE schema oewizard builds (-scale). 1 is about 1 GB of table data (indexes come on top), "
    + "so 0.1 is a small test schema and 10 a large one. Bigger takes longer to load.",
  threads: "Threads oewizard uses to load one PDB's schema (-tc). More threads load faster but use more CPU "
    + "on this server and on the database.",
  tablespace: "Tablespace oewizard creates and fills with the schema's tables and indexes (-ts), e.g. SOETBS.",
  parallel: "How many PDBs are loaded at the same time, each by its own oewizard. 1 loads them one after "
    + "another. As soon as one finishes, the next one starts.",
  keep_going: KEEP_GOING,
  oewizard_path: "Full path of the Swingbench oewizard program on this server. It creates and loads the SOE schema.",
  sbutil_path: "Full path of the Swingbench sbutil program on this server. It grows SOE schemas that already exist.",
  sbutil_dup: "How many times sbutil duplicates the existing data (-dup). Higher numbers make the schema much "
    + "bigger and take longer.",
  sbutil_parallel: "Degree of parallelism sbutil uses inside the database for one schema (-parallel). Higher is "
    + "faster but puts more load on the CDB.",
  create_parallel: "How many PDBs are created at the same time, each in its own sqlplus session. 1 creates them "
    + "one after another, as create_pdbs.sh does; as soon as one finishes, the next one starts. After a failure no "
    + "new PDB starts; the ones already running finish. Each CREATE PLUGGABLE DATABASE copies the seed's datafiles, "
    + "so higher numbers put more I/O load on the storage.",
  grow_parallel: "How many sbutil processes run at the same time, one per schema in a PDB. 1 grows them one after "
    + "another; as soon as one finishes, the next one starts.",
  check_timeout: "Seconds to wait for one PDB's SOE login and check. A PDB that has not answered by then is "
    + "marked as timed out (failed).",
  check_parallel: "How many PDBs are checked at the same time. Each check is one short sqlplus session.",
  skip_unreachable: "Before charbench starts, every PDB's SOE login is checked. Ticked: PDBs that fail the check "
    + "are left out and the workload runs on the rest. Unticked: any failed check stops the whole run.",
  users: "Simulated users charbench runs against each PDB (-uc). Total sessions are this number times the number "
    + "of PDBs, e.g. 8 users × 250 PDBs = 2,000 sessions. From 1,000 sessions the app asks you to confirm.",
  runtime: "How long each charbench runs (-rt), as HH:MM, e.g. 00:30 for half an hour. HH:MM:SS also works.",
  charbench_path: "Full path of the Swingbench charbench program on this server, the command-line load generator.",
  config_xml: "Swingbench configuration file charbench reads (-c). It defines the SOE transactions and how often "
    + "each runs, e.g. SOE_Server_Side_V2.xml.",
  disable_txns: "Comma-separated short names of SOE transactions to switch off (-di), e.g. SQ,WQ,WA. Leave it "
    + "empty to run every transaction in the config file. The short names are listed in the config XML.",
  start_delay: "Seconds to wait between starting one PDB's charbench and the next. 0 starts them all at once; "
    + "decimals such as 0.5 work. A delay spreads the logins out. With 100 or more PDBs and no delay the app "
    + "asks you to confirm.",
  log_dir: "Folder on this server where runs write their logs and results. Each run gets its own subfolder "
    + "run-<id>, and a link named latest points to the newest one. Must be an absolute path; created if missing.",

  // form-only fields
  profile_name: "A name for this set of defaults, e.g. one per cluster. 1 to 64 characters: letters, digits, "
    + "space, dot, underscore or dash.",
  active_profile: "The active profile fills in the default values on every form. Switching it does not change "
    + "runs that are already going.",
  force: "Also load PDBs this app has already loaded. Normally such a PDB is skipped when its CON_UID is "
    + "unchanged (it was not dropped and recreated since). The existing schema is loaded again.",
  own_tablespace: "Ticked: this schema gets its own tablespace, named after the prefix (e.g. BATCH1_SOETBS), "
    + "created by oewizard. Unticked: it shares the profile's tablespace with the other schemas.",
  include_datafiles: "Ticked: DROP … INCLUDING DATAFILES deletes the PDB's datafiles from disk. Unticked: "
    + "KEEP DATAFILES leaves them; Oracle only allows that for PDBs that were unplugged first (else ORA-65179).",
  use_wallet: "Choose Yes when the CDB uses a TDE wallet (keystore): each new PDB then gets its own master "
    + "encryption key. Choose No for a CDB without TDE; no key step runs.",
  existing_action: "Some PDBs of the range already exist. Drop and recreate them (their data is lost), skip "
    + "them and create only the missing ones, or abort without changing anything.",
  confirm_delete: "Safety check: type DELETE in capitals to confirm dropping exactly the PDBs listed above.",
  heavy_ok: "Shown when the run would open 1,000 or more sessions, or start 100 or more PDBs at once. Tick to "
    + "confirm that this server and the CDB can take it.",
  schemas: "The Swingbench schemas to grow. Every picked schema is increased in every PDB of the range. The count "
    + "shows in how many PDBs this app recorded loading that schema.",
  other_schemas: "Schemas missing from the list above, e.g. loaded outside this app. Separate them with commas; "
    + "BATCH3 and BATCH3_SOE both mean the user BATCH3_SOE.",
  pdb_admin_password: "Password of the local admin user pdbadmin created in each new PDB "
    + "(CREATE PLUGGABLE DATABASE … ADMIN USER pdbadmin). Used for this run only, never stored.",
  wallet_password: "Password of the CDB's TDE keystore. It is needed to create the master key in each new PDB "
    + "(ADMINISTER KEY MANAGEMENT SET KEY). Used for this run only, never stored.",
  soe_password_check: "Password of the SOE schema user in the PDBs, used to log in to each one. Kept in server "
    + "memory for this run only and passed to sqlplus on standard input.",
  workload_schema: "Database user that owns the workload's tables (Sales History: SH, TPC-H: TPCH, ...). It is "
    + "filled from the UserName in the config XML. charbench and the connection check log in as this user, so "
    + "the password below is this user's.",
  soe_password_workload: "Password of the user that logs in to the PDBs (the SOE schema user, or the Run as "
    + "user when one is set), used for the connection check and by charbench. Kept for this run only and masked "
    + "in every log.",
  workload_user: "Another database user that runs the workload on the SOE schema instead of the schema owner, "
    + "e.g. SOE_APP. Leave it empty to log in as SOE (or <PREFIX>_SOE). The user must exist in every PDB with "
    + "SELECT, INSERT, UPDATE and DELETE on the schema's tables, SELECT on its sequences and EXECUTE on its "
    + "ORDERENTRY package, and the unqualified names Swingbench uses must resolve to the schema (synonyms, or a "
    + "logon trigger that sets CURRENT_SCHEMA). The connection check verifies this; the plan shows SQL that "
    + "sets it up.",
  soe_password_load: "Password oewizard gives the new schema user (-p). Use the same one later for checks and "
    + "workloads. Kept for this run only and masked in every log.",
  soe_password_increase: "Password of the schema users being increased (sbutil -p). It must be the same for "
    + "every picked schema. Kept for this run only and masked in every log.",
  sys_password_load: "SYS password of the CDB. oewizard logs in as SYS to create the schema user and its "
    + "tablespace (-dba \"sys as sysdba\" -dbap). Kept for this run only.",
  sys_password_increase: "SYS password of the CDB, used only for the pre-flight query that checks the PDBs are "
    + "open (Remote mode). Kept for this run only.",
  sys_session_password: "SYS password of the CDB for Remote mode. It is checked with a SYSDBA login, then kept in "
    + "server memory for this browser only and never written to disk.",
  sys_session_hours: "How long the server keeps the SYS password for this browser before asking again.",
  login_user: "Your login for this app, created by an admin on the Users page. It is not a database account.",
  login_password: "The password of your app login. Ask an admin to reset it if you forgot it.",
  new_username: "Login name for the new person. Starts with a letter; letters, digits, dot, underscore or dash, "
    + "at most 32 characters.",
  role: "Admin: can do everything, including managing users. Operator: can do everything except managing users.",
  new_password: "The new login password, at least 10 characters.",
  repeat_password: "Type the same password again to rule out typos.",
  current_password: "Your current login password, to prove it is you.",
  delete_user_confirm: "Safety check: type the user name exactly to confirm deleting this login.",
};

type Page = "create" | "drop" | "load" | "increase" | "check" | "workload";

const PAGE_INFO: Record<Page, Record<string, string>> = {
  create: { first: rangeFirst("to create"), last: rangeLast("to create"), parallel: FIELD_INFO.create_parallel },
  drop: { first: rangeFirst("to drop"), last: rangeLast("to drop") },
  load: { first: rangeFirst("to load SOE into"), last: rangeLast("to load SOE into") },
  increase: {
    first: rangeFirst("whose schemas are increased"), last: rangeLast("whose schemas are increased"),
    dup: FIELD_INFO.sbutil_dup, parallel: FIELD_INFO.grow_parallel,
  },
  check: { first: rangeFirst("to check"), last: rangeLast("to check") },
  workload: { first: rangeFirst("to run the workload on"), last: rangeLast("to run the workload on"),
    run_as_user: FIELD_INFO.workload_user },
};

/** Explanation for a field of one of the run forms: page-specific text first, then the shared one. */
export function infoFor(page: Page, field: string): string | undefined {
  return PAGE_INFO[page][field] ?? FIELD_INFO[field];
}
