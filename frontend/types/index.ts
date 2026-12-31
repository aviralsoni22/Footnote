// Field names match the server's JSON exactly, so a search for one finds both sides.

export interface DemoAccount {
  username: string;
  password: string; // no secret: the login screen shows it
  type: string;
}

export interface Account {
  username: string;
  type: string; // such as Finance analyst
  role: string;
  groups: string[];
  is_demo: boolean; // a demo account, which everyone shares
  may_manage_reports: boolean;
  must_change_password: boolean; // an admin made the one they have
  may_manage_people: boolean;
  narrower_groups: Record<string, string[]>; // for each group, those that can keep some of its people out
  file_types: Record<string, string>; // what the server can read, such as ".txt": "text (.txt)"
  upload_megabytes: number;
  chart_pages: number; // the most pages with charts read in one file; 0 if charts are off
  chart_dollars: number;
  put_back_minutes: number; // a public demo goes back to how it was, this long after the first change. 0 if never
}

export interface Person {
  username: string;
  type: string;
  active: boolean;
  has_password: boolean;
  last_login: string | null;
}

export interface Office {
  people: Person[];
  types: Type[];
  roles: Role[]; // the one with the fewest rights first
  groups: string[];
  changes: AccessChange[]; // the newest first
}

export interface Role {
  name: string;
  may_manage_reports: boolean;
  may_manage_people: boolean;
}

export interface AccessChange {
  at: string;
  who: string;
  what: string;
  before: string; // empty for something new
  after: string; // empty for something deleted
}

// What the people of one type may do (its role) and read (its groups).
export interface Type {
  id: number;
  name: string;
  role: string;
  groups: string[];
}

export interface Report {
  id: number;
  subject: string | null; // what it is about, null until the file has been read
  period: string; // such as 2026 or 2026 Q2, or empty if it gives none
  report_type: string | null;
  file_name: string;
  state: 'Loading' | 'Ready' | 'Needs attention';
  note?: string | null; // only for those who manage reports
  groups: string[];
}

export interface Example {
  report_id: number;
  title: string;
  question: string;
  several_steps: boolean;
}

export interface Source {
  id: string;
  report_id: number;
  subject: string;
  period: string;
  report_type: string;
  kind: 'text' | 'table' | 'chart';
  page_index: number;
  printed_page: number | null;
  place?: string | null; // where it stands in a file without pages, such as "lines 61 to 118"
  figures: string[]; // the numbers to highlight, as the page prints them
}

export interface Calculation {
  id: string; // such as R1, or empty if the answer does not refer to it
  formula: string;
  notes: string[];
  sources: string[];
}

export interface Answer {
  text: string;
  refused: boolean;
  warnings: string[];
  reads_chart: boolean; // a model read a cited chart, so its figures are not proved
  proved: string[]; // the figures in the text that passed every check, as they are written there
  worked_out: Calculation[];
  sources: Source[];
  cost: number | null;
  saved_seconds_ago?: number; // only if this answer was kept from an earlier time
  partly_private: boolean; // the chosen reports have pages this person may not read
}

export type AskEvent =
  | { reports: number[] }
  | { step: string }
  | { answer: Answer }
  | { error: string };

// A page of a report, for a manager who chooses which ones are private.
export interface PageToMark {
  page_index: number;
  printed_page: number | null;
  place?: string | null;
  readers: string; // the group that may read it
  sections: string[];
}

export interface ReportPage {
  has_picture: boolean; // only a page of a PDF has one
  passages: { id: string; text: string }[];
}
