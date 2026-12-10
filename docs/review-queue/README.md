# Lectionary Review Queue

Generated from the committed package data (`packages/lectionary-data/data/`) as of **2026-12-10**. Repeated daily occurrences across 2026–2028 are collapsed into one row carrying `next_civil_date` and `all_civil_dates`, followed by active/held reverse-index entries without 2026–2028 daily occurrences.

Full machine-readable queue: [review_queue.csv](review_queue.csv)

## Queue Sizes by Action Type

| Action | Queue rows (total) | Dated 2026–2028 (collapsed) | Reverse-only / held |
| --- | ---: | ---: | ---: |
| `resolve_psalm_equivalence` (Resolve Psalm numbering equivalence) | 29 | 29 | 0 |
| `settle_source_conflict` (Settle a source conflict) | 14 | 9 | 5 |
| `answer_open_question` (Answer an open question) | 492 | 26 | 466 |
| `check_in_coptic_reader` (Check in Coptic Reader) | 6559 | 4658 | 1901 |
| **Total** | **7094** | **4722** | **2372** |

## Queue Rows by Current Status

| `current_status` | Queue rows |
| --- | ---: |
| `current_public_or_local_reference` | 6876 |
| `current_working_source_not_coptic_reader_checked` | 158 |
| `pending_coptic_reader_review` | 31 |
| `pending_psalm_equivalence_unresolved` | 29 |

## Near-Term Priority Preview by Action Group

### Resolve Psalm numbering equivalence (`resolve_psalm_equivalence`, 29 rows)

| Next date | Coptic date | Occasion | Service / Hour | Slot | Reference | Status | Question |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 2027-01-01 | Kiahk 23 | Kiahk 23 | Liturgy | Psalm | Psalms 77:61-63 | `pending_psalm_equivalence_unresolved` | Confirm exact Coptic Reader Psalm text and MT/LXX numbering equivalence for Kiahk 23 (Liturgy, Psalms 77:61-63). |
| 2027-01-01 | Kiahk 23 | Kiahk 23 | Matins | Psalm | Psalms 88:13-15 | `pending_psalm_equivalence_unresolved` | Confirm exact Coptic Reader Psalm text and MT/LXX numbering equivalence for Kiahk 23 (Matins, Psalms 88:13-15). |
| 2027-01-01 | Kiahk 23 | Kiahk 23 | Vespers | Psalm | Psalms 131:7,8 | `pending_psalm_equivalence_unresolved` | Confirm exact Coptic Reader Psalm text and MT/LXX numbering equivalence for Kiahk 23 (Vespers, Psalms 131:7,8). |
| 2027-02-07 | Toba 30 | First Sunday of Meshir | Liturgy | Psalm | Ps 96:4,96:6 | `pending_psalm_equivalence_unresolved` | Confirm exact Coptic Reader Psalm text and MT/LXX numbering equivalence for First Sunday of Meshir (Liturgy, Ps 96:4,96:6). |
| 2027-02-07 | Toba 30 | First Sunday of Meshir | Matins | Psalm | Ps 119:73,119:105 | `pending_psalm_equivalence_unresolved` | Confirm exact Coptic Reader Psalm text and MT/LXX numbering equivalence for First Sunday of Meshir (Matins, Ps 119:73,119:105). |
| 2027-02-07 | Toba 30 | First Sunday of Meshir | Vespers | Psalm | Ps 82:6,82:8 | `pending_psalm_equivalence_unresolved` | Confirm exact Coptic Reader Psalm text and MT/LXX numbering equivalence for First Sunday of Meshir (Vespers, Ps 82:6,82:8). |
| 2027-02-14 | Amshir 7 | Second Sunday of Meshir | Liturgy | Psalm | Ps 96:7-8 | `pending_psalm_equivalence_unresolved` | Confirm exact Coptic Reader Psalm text and MT/LXX numbering equivalence for Second Sunday of Meshir (Liturgy, Ps 96:7-8). |
| 2027-02-14 | Amshir 7 | Second Sunday of Meshir | Matins | Psalm | Ps 24:3-4 | `pending_psalm_equivalence_unresolved` | Confirm exact Coptic Reader Psalm text and MT/LXX numbering equivalence for Second Sunday of Meshir (Matins, Ps 24:3-4). |
| 2027-02-14 | Amshir 7 | Second Sunday of Meshir | Vespers | Psalm | Ps 15:1-2 | `pending_psalm_equivalence_unresolved` | Confirm exact Coptic Reader Psalm text and MT/LXX numbering equivalence for Second Sunday of Meshir (Vespers, Ps 15:1-2). |
| 2027-02-21 | Amshir 14 | Third Sunday of Meshir | Liturgy | Psalm | Ps 89:1,89:6 | `pending_psalm_equivalence_unresolved` | Confirm exact Coptic Reader Psalm text and MT/LXX numbering equivalence for Third Sunday of Meshir (Liturgy, Ps 89:1,89:6). |
| 2027-02-21 | Amshir 14 | Third Sunday of Meshir | Matins | Psalm | Ps 89:49,89:52 | `pending_psalm_equivalence_unresolved` | Confirm exact Coptic Reader Psalm text and MT/LXX numbering equivalence for Third Sunday of Meshir (Matins, Ps 89:49,89:52). |
| 2027-02-21 | Amshir 14 | Third Sunday of Meshir | Vespers | Psalm | Ps 17:3,17:15 | `pending_psalm_equivalence_unresolved` | Confirm exact Coptic Reader Psalm text and MT/LXX numbering equivalence for Third Sunday of Meshir (Vespers, Ps 17:3,17:15). |
| 2027-02-28 | Amshir 21 | Fourth Sunday of Meshir | Liturgy | Psalm | Ps 24:1-2 | `pending_psalm_equivalence_unresolved` | Confirm exact Coptic Reader Psalm text and MT/LXX numbering equivalence for Fourth Sunday of Meshir (Liturgy, Ps 24:1-2). |
| 2027-02-28 | Amshir 21 | Fourth Sunday of Meshir | Matins | Psalm | Ps 89:1,89:11 | `pending_psalm_equivalence_unresolved` | Confirm exact Coptic Reader Psalm text and MT/LXX numbering equivalence for Fourth Sunday of Meshir (Matins, Ps 89:1,89:11). |
| 2027-02-28 | Amshir 21 | Fourth Sunday of Meshir | Vespers | Psalm | Ps 92:4-5 | `pending_psalm_equivalence_unresolved` | Confirm exact Coptic Reader Psalm text and MT/LXX numbering equivalence for Fourth Sunday of Meshir (Vespers, Ps 92:4-5). |

_Showing first 15 of 29 rows; see [review_queue.csv](review_queue.csv) for all rows._

### Settle a source conflict (`settle_source_conflict`, 14 rows)

| Next date | Coptic date | Occasion | Service / Hour | Slot | Reference | Status | Question |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 2027-08-02 | Abib 26 | Feast of St. Joseph the Carpenter | Liturgy | Gospel | Matt 2:13-23 | `current_public_or_local_reference` | Abib 26 Gospel conflict (St. Joseph's vs prophets' set): which set does Coptic Reader read for Liturgy (Matt 2:13-23)? |
| 2027-08-02 | Abib 26 | Feast of St. Joseph the Carpenter | Matins | Gospel | Matt 12:15-23 | `current_public_or_local_reference` | Abib 26 Gospel conflict (St. Joseph's vs prophets' set): which set does Coptic Reader read for Matins (Matt 12:15-23)? |
| 2027-08-02 | Abib 26 | Feast of St. Joseph the Carpenter | Vespers | Gospel | Matt 4:12-17 | `current_public_or_local_reference` | Abib 26 Gospel conflict (St. Joseph's vs prophets' set): which set does Coptic Reader read for Vespers (Matt 4:12-17)? |
| 2027-08-29 | Mesra 23 | The fourth Sunday of Mesra | Vespers | Gospel | Lk 17:20-36 | `current_public_or_local_reference` | Settle competing source witnesses for The fourth Sunday of Mesra Vespers Gospel (Lk 17:20-36) in Coptic Reader. |
| 2028-08-02 | Abib 26 | Abib 26 | Liturgy | Gospel | Matt 23:13-26 | `current_public_or_local_reference` | Abib 26 Gospel conflict (St. Joseph's vs prophets' set): which set does Coptic Reader read for Liturgy (Matt 23:13-26)? |
| 2028-08-02 | Abib 26 | Abib 26 | Matins | Gospel | Matt 17:1-9 | `current_public_or_local_reference` | Abib 26 Gospel conflict (St. Joseph's vs prophets' set): which set does Coptic Reader read for Matins (Matt 17:1-9)? |
| 2028-08-02 | Abib 26 | Abib 26 | Vespers | Gospel | Lk 11:37-51 | `current_public_or_local_reference` | Abib 26 Gospel conflict (St. Joseph's vs prophets' set): which set does Coptic Reader read for Vespers (Lk 11:37-51)? |
| 2028-09-18 | Tout 8 | Tout 8 | Liturgy | Gospel | Matt 23:13-26 | `current_public_or_local_reference` | Settle competing source witnesses for Tout 8 Liturgy Gospel (Matt 23:13-26) in Coptic Reader. |
| 2028-11-20 | Hatour 11 | Hator 11 | Vespers | Gospel | Matt 10:24-33 | `current_public_or_local_reference` | Hator 11 Vespers Gospel conflict (Matt 10:24-33 vs Mark 14:3-9): confirm Coptic Reader reading (currently Matt 10:24-33). |
| (undated) | abib-26 | Feast of St. Joseph the Carpenter | liturgy_gospel | liturgy_gospel | Matt 2:13-23 | `current_public_or_local_reference` | Abib 26 Gospel conflict (St. Joseph's vs prophets' set): which set does Coptic Reader read for liturgy_gospel (Matt 2:13-23)? |
| (undated) | abib-26 | Feast of St. Joseph the Carpenter | matins_gospel | matins_gospel | Matt 12:15-23 | `current_public_or_local_reference` | Abib 26 Gospel conflict (St. Joseph's vs prophets' set): which set does Coptic Reader read for matins_gospel (Matt 12:15-23)? |
| (undated) | abib-26 | Feast of St. Joseph the Carpenter | vespers_gospel | vespers_gospel | Matt 4:12-17 | `current_public_or_local_reference` | Abib 26 Gospel conflict (St. Joseph's vs prophets' set): which set does Coptic Reader read for vespers_gospel (Matt 4:12-17)? |
| (undated) | hatour-11 | Hatur 11 | vespers_gospel | vespers_gospel | Mark 14:3-9 | `current_public_or_local_reference` | Hator 11 Vespers Gospel conflict (Matt 10:24-33 vs Mark 14:3-9): confirm Coptic Reader reading (currently Mark 14:3-9). |
| (undated) | Mesra 4 | annual Sundays by Coptic month/week | vespers_gospel | vespers_gospel | Lk 17:20-37 | `current_public_or_local_reference` | Settle competing source witnesses for annual Sundays by Coptic month/week vespers_gospel vespers_gospel (Lk 17:20-37) in Coptic Reader. |

### Answer an open question (`answer_open_question`, 492 rows)

| Next date | Coptic date | Occasion | Service / Hour | Slot | Reference | Status | Question |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 2027-01-19 | Toba 11 | liturgy_of_the_waters | Liturgy of Blessing of the Water | main_readings | 1Cor 10:1-13 | `current_public_or_local_reference` | Verify liturgy_of_the_waters (Liturgy of Blessing of the Water, main_readings: 1Cor 10:1-13) in Coptic Reader / identify exact print edition and confirm rite policy. |
| 2027-01-19 | Toba 11 | liturgy_of_the_waters | Liturgy of Blessing of the Water | main_readings | Ps 114:3 (LXX Ps 113:3) | `current_public_or_local_reference` | Verify liturgy_of_the_waters (Liturgy of Blessing of the Water, main_readings: Ps 114:3 (LXX Ps 113:3)) in Coptic Reader / identify exact print edition and confirm rite policy. |
| 2027-01-19 | Toba 11 | liturgy_of_the_waters | Liturgy of Blessing of the Water | main_readings | Ps 114:5 (LXX Ps 113:5) | `current_public_or_local_reference` | Verify liturgy_of_the_waters (Liturgy of Blessing of the Water, main_readings: Ps 114:5 (LXX Ps 113:5)) in Coptic Reader / identify exact print edition and confirm rite policy. |
| 2027-01-19 | Toba 11 | liturgy_of_the_waters | Liturgy of Blessing of the Water | main_readings | Matt 3:1-17 | `current_public_or_local_reference` | Verify liturgy_of_the_waters (Liturgy of Blessing of the Water, main_readings: Matt 3:1-17) in Coptic Reader / identify exact print edition and confirm rite policy. |
| 2027-01-19 | Toba 11 | liturgy_of_the_waters | Liturgy of Blessing of the Water | prophecies | Hab 3:2-19 | `current_public_or_local_reference` | Verify liturgy_of_the_waters (Liturgy of Blessing of the Water, prophecies: Hab 3:2-19) in Coptic Reader / identify exact print edition and confirm rite policy. |
| 2027-01-19 | Toba 11 | liturgy_of_the_waters | Liturgy of Blessing of the Water | prophecies | Isa 35:1-2 | `current_public_or_local_reference` | Verify liturgy_of_the_waters (Liturgy of Blessing of the Water, prophecies: Isa 35:1-2) in Coptic Reader / identify exact print edition and confirm rite policy. |
| 2027-01-19 | Toba 11 | liturgy_of_the_waters | Liturgy of Blessing of the Water | prophecies | Isa 40:1-5 | `current_public_or_local_reference` | Verify liturgy_of_the_waters (Liturgy of Blessing of the Water, prophecies: Isa 40:1-5) in Coptic Reader / identify exact print edition and confirm rite policy. |
| 2027-01-19 | Toba 11 | liturgy_of_the_waters | Liturgy of Blessing of the Water | prophecies | Isa 9:1-2 | `current_public_or_local_reference` | Verify liturgy_of_the_waters (Liturgy of Blessing of the Water, prophecies: Isa 9:1-2) in Coptic Reader / identify exact print edition and confirm rite policy. |
| 2027-01-19 | Toba 11 | liturgy_of_the_waters | Liturgy of Blessing of the Water | prophecies | Bar 3:36-4:4 | `current_public_or_local_reference` | Verify liturgy_of_the_waters (Liturgy of Blessing of the Water, prophecies: Bar 3:36-4:4) in Coptic Reader / identify exact print edition and confirm rite policy. |
| 2027-01-19 | Toba 11 | liturgy_of_the_waters | Liturgy of Blessing of the Water | prophecies | Ezek 36:24-29 | `current_public_or_local_reference` | Verify liturgy_of_the_waters (Liturgy of Blessing of the Water, prophecies: Ezek 36:24-29) in Coptic Reader / identify exact print edition and confirm rite policy. |
| 2027-01-19 | Toba 11 | liturgy_of_the_waters | Liturgy of Blessing of the Water | prophecies | Ezek 47:1-9 | `current_public_or_local_reference` | Verify liturgy_of_the_waters (Liturgy of Blessing of the Water, prophecies: Ezek 47:1-9) in Coptic Reader / identify exact print edition and confirm rite policy. |
| 2027-04-29 | Baramouda 21 | Great Thursday | Eleventh Hour | OT2 | Isa 19:19-25 | `current_working_source_not_coptic_reader_checked` | Confirm Great Thursday Eleventh Hour Isa 19:19-25 in Coptic Reader (Q5 printed-evidence rule). |
| 2027-07-12 | Abib 5 | liturgy_of_the_waters | Liturgy of Blessing of the Water | main_readings | Heb 10:22-38 | `current_public_or_local_reference` | Verify liturgy_of_the_waters (Liturgy of Blessing of the Water, main_readings: Heb 10:22-38) in Coptic Reader / identify exact print edition and confirm rite policy. |
| 2027-07-12 | Abib 5 | liturgy_of_the_waters | Liturgy of Blessing of the Water | main_readings | Ps 51:7 (LXX Ps 50:9) | `current_public_or_local_reference` | Verify liturgy_of_the_waters (Liturgy of Blessing of the Water, main_readings: Ps 51:7 (LXX Ps 50:9)) in Coptic Reader / identify exact print edition and confirm rite policy. |
| 2027-07-12 | Abib 5 | liturgy_of_the_waters | Liturgy of Blessing of the Water | main_readings | Ps 51:10 (LXX Ps 50:12) | `current_public_or_local_reference` | Verify liturgy_of_the_waters (Liturgy of Blessing of the Water, main_readings: Ps 51:10 (LXX Ps 50:12)) in Coptic Reader / identify exact print edition and confirm rite policy. |

_Showing first 15 of 492 rows; see [review_queue.csv](review_queue.csv) for all rows._

### Check in Coptic Reader (`check_in_coptic_reader`, 6559 rows)

| Next date | Coptic date | Occasion | Service / Hour | Slot | Reference | Status | Question |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 2026-12-10 | Kiahk 1 | Kiahk 1 | Liturgy | Acts of the Apostles | Acts 20:17-38 | `current_public_or_local_reference` | Verify Kiahk 1 Liturgy Acts of the Apostles (Acts 20:17-38) in Coptic Reader. |
| 2026-12-10 | Kiahk 1 | Kiahk 1 | Liturgy | Catholic Epistle | 1Pet 5:1-14 | `current_public_or_local_reference` | Verify Kiahk 1 Liturgy Catholic Epistle (1Pet 5:1-14) in Coptic Reader. |
| 2026-12-10 | Kiahk 1 | Kiahk 1 | Liturgy | Gospel | Jn 10:1-16 | `current_public_or_local_reference` | Verify Kiahk 1 Liturgy Gospel (Jn 10:1-16) in Coptic Reader. |
| 2026-12-10 | Kiahk 1 | Kiahk 1 | Liturgy | Pauline Epistle | 2Tim 3:10-4:22 | `current_public_or_local_reference` | Verify Kiahk 1 Liturgy Pauline Epistle (2Tim 3:10-4:22) in Coptic Reader. |
| 2026-12-10 | Kiahk 1 | Kiahk 1 | Liturgy | Psalm | Ps 73:23-24,73:28 (LXX Ps 72:23-24; Ps 72:28) | `current_public_or_local_reference` | Verify Kiahk 1 Liturgy Psalm (Ps 73:23-24,73:28 (LXX Ps 72:23-24; Ps 72:28)) in Coptic Reader. |
| 2026-12-10 | Kiahk 1 | Kiahk 1 | Matins | Gospel | Lk 6:17-23 | `current_public_or_local_reference` | Verify Kiahk 1 Matins Gospel (Lk 6:17-23) in Coptic Reader. |
| 2026-12-10 | Kiahk 1 | Kiahk 1 | Matins | Psalm | Ps 110:4-5,110:7 (LXX Ps 109:4-5; Ps 109:7) | `current_public_or_local_reference` | Verify Kiahk 1 Matins Psalm (Ps 110:4-5,110:7 (LXX Ps 109:4-5; Ps 109:7)) in Coptic Reader. |
| 2026-12-10 | Kiahk 1 | Kiahk 1 | Vespers | Gospel | Matt 4:23-5:16 | `current_public_or_local_reference` | Verify Kiahk 1 Vespers Gospel (Matt 4:23-5:16) in Coptic Reader. |
| 2026-12-10 | Kiahk 1 | Kiahk 1 | Vespers | Psalm | Ps 132:9-10,132:17-18 (LXX Ps 131:9-10; Ps 131:17-18) | `current_public_or_local_reference` | Verify Kiahk 1 Vespers Psalm (Ps 132:9-10,132:17-18 (LXX Ps 131:9-10; Ps 131:17-18)) in Coptic Reader. |
| 2026-12-11 | Kiahk 2 | Kiahk 2 | Liturgy | Acts of the Apostles | Acts 18:24-19:6 | `current_public_or_local_reference` | Verify Kiahk 2 Liturgy Acts of the Apostles (Acts 18:24-19:6) in Coptic Reader. |
| 2026-12-11 | Kiahk 2 | Kiahk 2 | Liturgy | Catholic Epistle | James 5:9-20 | `current_public_or_local_reference` | Verify Kiahk 2 Liturgy Catholic Epistle (James 5:9-20) in Coptic Reader. |
| 2026-12-11 | Kiahk 2 | Kiahk 2 | Liturgy | Gospel | Lk 12:32-44 | `current_public_or_local_reference` | Verify Kiahk 2 Liturgy Gospel (Lk 12:32-44) in Coptic Reader. |
| 2026-12-11 | Kiahk 2 | Kiahk 2 | Liturgy | Pauline Epistle | Heb 11:32-12:2 | `current_public_or_local_reference` | Verify Kiahk 2 Liturgy Pauline Epistle (Heb 11:32-12:2) in Coptic Reader. |
| 2026-12-11 | Kiahk 2 | Kiahk 2 | Liturgy | Psalm | Ps 92:12-13 (LXX Ps 91:12-13) | `current_public_or_local_reference` | Verify Kiahk 2 Liturgy Psalm (Ps 92:12-13 (LXX Ps 91:12-13)) in Coptic Reader. |
| 2026-12-11 | Kiahk 2 | Kiahk 2 | Matins | Gospel | Lk 19:11-19 | `current_public_or_local_reference` | Verify Kiahk 2 Matins Gospel (Lk 19:11-19) in Coptic Reader. |

_Showing first 15 of 6559 rows; see [review_queue.csv](review_queue.csv) for all rows._

## Open Questions Reconciliation (`open_questions_for_george.md`)

Root `open_questions_for_george.md` retains 16 top-level items (13 `Q*` items and 3 retained source-limitation bullets) plus a closing Psalm 41:9 note. The separate immutable design-layer log `audit_artifacts/open_questions_for_george.md` includes older June 2026 design-layer residue (its P2 #1 `Jer 9:6-10` vs `9:7-11` item was subsequently answered in 1.3.13). Nothing below alters historical files.

| Item | Topic | Reconciliation state | Citation | Notes |
| --- | --- | --- | --- | --- |
| **Q1** | Pascha eve display names (Coptic 'Eve of Tuesday' vs civil 'Monday night') | Implemented default (open for override) | 1.3.7 H3 / 1.3.8 L4 (`docs/history/LECTIONARY_1_3_7_RELEASE.md`, `docs/LECTIONARY_1_3_8_RELEASE.md`) | Uses Coptic eve labels while retaining civil-evening identifiers. |
| **Q2** | Normalize 'Epiphany' and 'Christmas Fast' in display labels vs raw | Implemented default (open for override) | 1.3.7 K6 (`docs/history/LECTIONARY_1_3_7_RELEASE.md`) | Normalized display labels (`Theophany`, `Nativity Fast`) added; raw labels preserved. |
| **Q3** | Kiahk 23 Matins Gospel: Matt 12:1-8 or Matt 17:1-9 | Answered in 1.3.7 | 1.3.7 R2 (`docs/history/LECTIONARY_1_3_7_RELEASE.md`, `CHANGELOG.md`) | Coptic Reader weekday table confirmed Matt 12:1-8 (and Sunday Jan 2, 2028 Mark 3:28-35). |
| **Q4** | Displaced feasts (R3): drop from authoring or show as 'assigned in annual Katameros' | Open | 1.3.7 R3 (`open_questions_for_george.md`) | Descriptive seasonal-overlap metadata retained without deleting annual assignments. |
| **Q5** | Promote on printed Pascha-book evidence alone (Gal 3:1-6, Gal 6:14-18, Isa 19:19-25) or Reader only | Partially resolved (Isa 19:19-25 still open) | 1.3.7 H7 (`docs/history/LECTIONARY_1_3_7_RELEASE.md`, `open_questions_for_george.md`) | Gal 6:14-18 confirmed in Reader; Gal 3:1-6 held historical; Isa 19:19-25 remains open. |
| **Q-L1** | Hator 11 Vespers Gospel: Matt 10:24-33 or Mark 14:3-9 | Open | 1.3.8 L6 (`coptic-reader-check-sheet.md`, `open_questions_for_george.md`) | Both witnesses carry conflict metadata; awaiting Coptic Reader check. |
| **Q-L2** | Tout 23 Marian day set intended or copy of Tout 21 | Open | 1.3.8 L8 (`coptic-reader-check-sheet.md`, `open_questions_for_george.md`) | Preserved as-is without reading or Synaxarium change. |
| **Q-L3** | Keep Tuesday of Pascha day hours out of Daily Readings until Coptic Reader confirms | Open | 1.3.8 L2 (`coptic-reader-check-sheet.md`, `open_questions_for_george.md`) | 6 suspect appointments held (`pending_coptic_reader_review`); broader Tuesday policy unanswered. |
| **Q-T2** | Keep superseded provenance rows in consumer reverse index or move to separate file | Open | 1.3.8 T-L1 (`open_questions_for_george.md`) | Superseded rows retained with `active: false, status: "removed"`. |
| **Q-LK1** | Abib 26: St. Joseph's Gospels (Matt 2:13-23) or prophets' set (Matt 23:13-26) | Open | 1.3.8 LK1 (`open_questions_for_george.md`) | All 6 rows carry `LK1_abib_26_conflicting_gospel_sets`; neither promoted. |
| **Q-LK2** | Single month spelling convention in display labels | Implemented default (open for override) | 1.3.8 LK2 (`open_questions_for_george.md`) | Follows Synaxarium catalog spellings (`Tout, Baba, Hatour, ...`). |
| **T-L7 limitation** | Great Thursday Water Liturgy uses retained Reader locator (no copticchurch witness) | Retained source limitation | 1.3.8 T-L7 (`open_questions_for_george.md`) | All 7 T-L7 appointments kept with source difference disclosed. |
| **LK3 week 49** | Two inactive Exodus witnesses carry unresolved source week 49 | Retained source limitation | 1.3.8 LK3 (`open_questions_for_george.md`) | Inactive witnesses preserved with unresolved week-49 disclosure. |
| **LK4 Tout 8** | Inactive Tout 8 Katameros Matt 23:13-36 endpoint difference | Retained source limitation | 1.3.8 LK4 (`open_questions_for_george.md`) | Inactive witness endpoint difference retained on check sheet. |
| **Q-LK3** | Do Coptic Reader Special captures count as Coptic Reader evidence for rite rows | Open | 1.3.8 L7 / LK7 (`open_questions_for_george.md`) | Retained Special captures attached while preserving `current_public_or_local_reference`. |
| **Q-TL6-EDITION** | Precise print editions for Saint Bishoy Agpeya and Palm Sunday PDF witnesses (11 rows) | Open | 1.3.8 LK7 (`open_questions_for_george.md`) | 11 rows await fresh Reader checks and exact print-edition identification. |
| **Psalm 41:9 note** | Qualified retained Brenton locus vs generic chapter-only MT Psalm 41:9 proposal | Retained limitation (open) | 1.3.8 LK9 (`open_questions_for_george.md`) | Qualified Brenton mapping preserved pending wider Psalm equivalence confirmation. |
| **Audit P2 #1 (audit_artifacts)** | Great Thursday Eve Ninth Hour: Jer 9:6-10 vs Jer 9:7-11 | Answered in 1.3.13 | 1.3.13 PK-3 (`docs/releases/lectionary-data-1.3.13.md`, commit `077a477` / `ea34b90`) | Reader confirmed Jer 9:7-11 (Brenton 9:6-10); API `24.9:6-10` retained as inactive witness. |
