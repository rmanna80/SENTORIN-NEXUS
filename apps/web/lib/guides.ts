/* Plain-language help for every screen: what it is for, what you should come away with, how to use it, and what it
   cannot tell you. Written for someone who has never seen the system. Shown by components/Guide.tsx. */
export type GuideText = { title: string; purpose: string; get: string; steps: string[]; limits?: string };

export const GUIDES: Record<string, GuideText> = {
  command: {
    title: "Command Center", purpose: "Your starting point: every case you belong to and what is waiting for you.",
    get: "A quick sense of where your attention is needed today.",
    steps: ["Open a case from the list.", "“Pending reviews” is the number of findings nobody has checked yet.", "Press Ctrl K anywhere to search across your cases."],
  },
  cases: {
    title: "Cases", purpose: "All the cases you are a member of. You only ever see cases you have been added to.",
    get: "The case you want to work on, or a new one.",
    steps: ["Click a case to open it.", "“New case” creates an empty case with you as lead.", "Add colleagues from inside the case."],
  },
  overview: {
    title: "Case Overview", purpose: "The home page of this case: what has been done, what needs you next, and the main numbers.",
    get: "Your next step. The four stages at the top show where the case stands.",
    steps: ["Add evidence in the Evidence Vault.", "Press “Run comprehensive case analysis” so the system examines everything.", "Review the findings it produces. Nothing is treated as verified until a person says so.", "Generate a report when you are ready."],
    limits: "The numbers describe the evidence and the review work. They never describe a person.",
  },
  evidence: {
    title: "Evidence Vault", purpose: "Every file in the case, exactly as it was uploaded. Originals are never changed.",
    get: "Confidence that each item is stored, fingerprinted and analysed, and a way to open any of them.",
    steps: ["Upload files and record who collected them, when and how.", "Check the status column: “Requires review” means it was analysed but has a note you should read; “Failed” or “Quarantined” items are not covered by any analysis.", "Click an item to examine it."],
    limits: "An identical second copy of a file is recorded as a duplicate and analysed through the first.",
  },
  "evidence-item": {
    title: "Evidence item", purpose: "One piece of evidence: the original, what was read from it, and its full handling history.",
    get: "What this item contains, what the system observed in it, and who has touched it.",
    steps: ["For photographs: zoom, adjust and switch overlays on to see detected objects (blue) and text (green).", "“Select region” lets you annotate or save a crop. Saved copies are stored separately and labelled as derived.", "For recordings: correct the machine transcript against the audio. Your correction is kept beside the original."],
    limits: "No detail is invented or enhanced. If text or an object cannot be made out, the result is “inconclusive”.",
  },
  images: {
    title: "Image Intelligence", purpose: "All photographs in the case, with what was read and detected in each.",
    get: "Photographs worth a closer look, and pairs that may show the same scene or object.",
    steps: ["Scan the grid for text and objects found.", "Select two photographs and choose “Compare side by side” to see what differs.", "Open any photograph for the full examination view."],
    limits: "People are never identified. Similar-looking photographs are candidates to check, not proof they show the same thing.",
  },
  documents: {
    title: "Document Intelligence", purpose: "Reports, statements and records, with statements that conflict shown side by side.",
    get: "Places where two documents give different times, dates, amounts, counts or descriptions.",
    steps: ["Read each pair of conflicting passages.", "Click a passage to open the source page.", "Decide which, if either, is right by checking outside the system."],
    limits: "Conflicts are only found when the two sentences are worded alike. The system never says which source is correct.",
  },
  media: {
    title: "Video and audio", purpose: "Recordings with machine transcripts and, for video, key frames.",
    get: "A searchable written version of what was said, and the moments in a video worth looking at.",
    steps: ["Play the recording alongside the transcript.", "Press “Correct” on any segment the machine got wrong.", "Step through key frames to see detected objects and on-screen text."],
    limits: "Transcripts contain errors, especially names and numbers. Tone, emotion and identity are never analysed.",
  },
  timeline: {
    title: "Case Timeline", purpose: "Every time the evidence mentions, put in order.",
    get: "The sequence of documented events, where sources disagree about time, and stretches nobody accounts for.",
    steps: ["Read the list from top to bottom. Click any row to open its source.", "Amber marks are conflicts or unexplained gaps.", "A blue bar means the source gives only a day or hour, so the event falls somewhere in that span."],
    limits: "Camera and file times come from device clocks, which can be wrong. Phrases like “the next morning” are listed but not placed.",
  },
  briefing: {
    title: "Case Briefing", purpose: "A one-page start for someone joining the case.",
    get: "Which items to read first and why, what is unresolved, what has been decided, what is missing, and what is still to do.",
    steps: ["Read the items under “Read these first” in order.", "Open each unresolved conflict and missing item.", "Check the open tasks and questions before starting new work."],
    limits: "The reading order reflects where the analysis leans, not what matters most. Evidence nothing cites may still be important. Nothing here is written by a language model.",
  },
  tasks: {
    title: "Leads & Tasks", purpose: "What people have decided needs doing: leads to follow, records to obtain, checks to make.",
    get: "Who is doing what, what is overdue, and what each finished task showed.",
    steps: ["Add a task here, or from “Add a task for this finding” on any finding.", "Press Start when work begins.", "To close a task, write what was done or why it is not being pursued."],
    limits: "Tasks are only ever created by people. The system does not decide what should be investigated, and a task says nothing about any person.",
  },
  people: {
    title: "Identifier Index", purpose: "An index of every telephone number, e-mail address, account, organisation and reference number the evidence mentions.",
    get: "For any number or name: every passage that mentions it, and what else is mentioned in the same passages.",
    steps: ["Pick a kind, then an entry.", "Click a passage to open it in its source.", "Click anything under “mentioned together” to follow it."],
    limits: "The list is alphabetical and carries no assessment of anyone. Being mentioned together is not a connection. Names of people are found by pattern, so an entry can be wrong: treat it as a lead to check.",
  },
  workspace: {
    title: "Unit Workspace", purpose: "One place that lays the system out for your kind of investigation: homicide, child abuse, fraud, narcotics and others.",
    get: "The screens that matter for that kind of case, in a sensible order; which sorts of evidence such cases usually hold and whether this case has them; what is not built yet; what the system will not do.",
    steps: ["Pick the kind of investigation.", "Press “Use this for the case” so your team sees the same workspace.", "Work down the list; anything marked “none read yet” may be evidence still to obtain."],
    limits: "This is guidance on where to look first. It does not change what analysis runs or what anyone can see. It was written from published material and has not been reviewed by serving investigators.",
  },
  messages: {
    title: "Messages & Contacts", purpose: "Text and chat messages from an export, read as conversations, and who contacts whom in call logs.",
    get: "Each conversation in time order with every message tied to its row in the file, a search within it, and a table of calls or messages per pair.",
    steps: ["Pick a conversation on the left.", "Search for words in it.", "Click the row reference on a message to open the file it came from."],
    limits: "Times are as written in the file and are not converted between time zones. “Marked deleted” repeats what the export says. A missing message may simply not be in the export. Nothing here interprets what was said.",
  },
  records: {
    title: "Records & Ledgers", purpose: "Spreadsheets in the case: payments, call logs, message exports.",
    get: "How each column was understood, totals by party, the busiest pairs, and any patterns found in the rows.",
    steps: ["Check that each column was read correctly.", "Read the patterns, then review each one in Investigative Findings.", "Rows also appear on the Case Timeline under “Record entries”."],
    limits: "A pattern in records has ordinary explanations and is never a conclusion about a person. Columns are understood from their names; an oddly named column may be ignored.",
  },
  graph: {
    title: "Evidence Graph", purpose: "A map of how items, places, names and events in the evidence connect.",
    get: "Links you may not have noticed, and how two things are connected.",
    steps: ["Solid lines are stated in the evidence. Dashed amber lines are possibilities to check.", "Click two nodes to find the path between them.", "Use the filters to reduce clutter."],
    limits: "How connected something looks says nothing about involvement or importance.",
  },
  map: {
    title: "Evidence Map", purpose: "Locations that are already written in the evidence, such as photo GPS tags.",
    get: "Where documented positions sit relative to each other.",
    steps: ["Click a point to see the item it came from.", "Addresses mentioned in documents are listed beside the map."],
    limits: "Nothing is looked up online and no address is converted to a position. Only coordinates already in your evidence appear.",
  },
  anomalies: {
    title: "Anomalies", purpose: "Irregularities in the records themselves: missing attachments, odd dates, copied documents, outlying numbers.",
    get: "A list of record problems to explain or fix.",
    steps: ["Read each item and its possible innocent explanations.", "Open the source to check.", "Severity rates the data problem only."],
    limits: "An anomaly is not a sign of wrongdoing. Most have ordinary explanations.",
  },
  hypotheses: {
    title: "Hypothesis Review", purpose: "Test your theory of what happened against the evidence, and against rival theories.",
    get: "For each claim in your theory: what supports it, what conflicts with it, and what nothing supports.",
    steps: ["Write your theory, one claim per sentence, and add it.", "Add at least one alternative explanation.", "In the comparison table, look at the last column: only evidence that relates differently to the theories helps you choose between them.", "Read the Skeptic’s challenges."],
    limits: "There is no score and no winner. “Supports” means the wording matches, not that the claim is proven.",
  },
  model: {
    title: "Case Model & Replay", purpose: "The whole case in one view, how it looked on any past date, and a way to stress-test it.",
    get: "What is established, what is assumed, what is uncertain, and which findings would fall if an item turned out to be unreliable.",
    steps: ["Replay: click any line in the change history to see the case as it stood then.", "What if: tick an item to exclude it, or to treat its times as wrong, then press Recalculate.", "Use “Return to now” to leave replay."],
    limits: "Replay covers evidence, findings, theories and questions. What-if changes nothing in the case.",
  },
  assistant: {
    title: "AI Case Assistant", purpose: "Ask questions about this case in plain language.",
    get: "Answers quoted from your evidence, each with a link to the exact source.",
    steps: ["Type a question or pick a suggested one.", "Click a citation number to open the source.", "If the evidence does not cover the question, it will say so."],
    limits: "It only knows this case’s evidence. It will not speculate about people or answer from general knowledge.",
  },
  findings: {
    title: "Investigative Findings", purpose: "Everything the analysis thinks is worth your attention, each with its evidence.",
    get: "A reviewed list: which findings you have confirmed, rejected or could not decide.",
    steps: ["Open a finding and read the cited passages.", "Consider the other explanations listed.", "Choose Verify, Partially verified, Inconclusive or Reject. Rejecting needs a short note."],
    limits: "Every finding is a lead to check, not a conclusion. Nothing is marked verified unless a person does it.",
  },
  reports: {
    title: "Reports", purpose: "Written summaries of the case for supervisors, prosecutors or the file.",
    get: "A document with every statement traced to evidence.",
    steps: ["Pick a report type and generate a draft.", "Review it. A supervisor approves it.", "Download as PDF or Word. Every download is logged."],
    limits: "Drafts are stamped DRAFT until approved.",
  },
  custody: {
    title: "Chain of Custody", purpose: "The complete handling record for every item: who did what and when.",
    get: "Proof that evidence has not been altered since it was uploaded.",
    steps: ["Filter by item to see its history.", "“Verify” re-checks that no entry has been changed or removed."],
    limits: "The record starts at upload. What happened to an item before then is what you entered at upload.",
  },
  audit: {
    title: "Audit Logs", purpose: "A permanent record of every action taken in the system.",
    get: "The ability to show who viewed, changed or exported anything.",
    steps: ["Filter by user, action or date.", "“Verify hash chain” confirms the log has not been tampered with."],
  },
  team: { title: "Team Management", purpose: "User accounts and roles.", get: "The right people with the right level of access.", steps: ["Create accounts and assign a role.", "Deactivating a user ends their sessions immediately.", "Case access is granted separately, inside each case."] },
  admin: { title: "System Administration", purpose: "Health of the system: storage, processing queue, models and security events.", get: "Early warning of problems.", steps: ["Check for failed jobs and security events.", "Confirm each analysis model shows as available."], limits: "Administrators cannot open case evidence unless added to the case." },
  settings: { title: "Settings", purpose: "Your account: password and two-step sign-in.", get: "A secure account.", steps: ["Turn on two-step sign-in with an authenticator app.", "Change your password here."] },
};

export function guideFor(path: string, search: string): string | null {
  if (path === "/") return "command";
  if (path === "/cases") return "cases";
  for (const k of ["team", "audit", "admin", "settings"]) if (path === `/${k}`) return k;
  const m = path.match(/^\/cases\/[^/]+(?:\/([^/]+))?(?:\/([^/]+))?/);
  if (!m) return null;
  if (!m[1]) return "overview";
  if (m[1] === "evidence") return m[2] ? "evidence-item" : "evidence";
  if (m[1] === "media") return "media";
  void search;
  return m[1] in GUIDES ? m[1] : null;
}
