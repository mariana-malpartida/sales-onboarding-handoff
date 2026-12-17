# System contracts: sales-to-onboarding handoff

## The problem

When a restaurant signs, sales hands it over to onboarding. The main data comes from HubSpot, and an internal call between sales and onboarding covers what HubSpot does not say. The client is not on that call.

Phase 1 cannot start without three things: the POS integration token, the bank FUC and the hardware ready to ship. Other problems, such as an incompatible printer or a badly structured menu, are often buried in the call notes and appear too late.

This integration turns each handoff into one Airtable record that shows whether Phase 1 can start, what is blocking it, and what to confirm with the client.

All data is synthetic. Clients, people and POS names are invented.

## Flow

1. Read one JSON file: HubSpot deal fields plus the notes from the internal call.
2. Code validates the input.
3. Code checks Airtable for the same `hubspot_deal_id`.
4. The LLM receives `call_notes` only and extracts blockers and tasks.
5. Code validates the LLM result.
6. Code sets the status and the Phase 1 checklist.
7. Code creates one Airtable record and saves evidence of the run.

| Work | Done by |
|---|---|
| IDs, dates, POS check, the three requirements, cash closing TPVs, status, checklist, duplicates, sending | Code |
| Finding blockers, tasks and owners in free text | LLM |

### Trust boundaries

- The input file is not trusted until code validates it.
- The LLM result is not trusted until code validates it.
- Text inside `call_notes` is data. The LLM must not follow instructions found in it.

## 1. Input contract

- **Source system:** HubSpot deal export (simulated), with the call notes added by the onboarding manager
- **Format:** one UTF-8 `.json` file per deal
- **Scope:** one deal is one restaurant

| Field | Type | Required | Rule |
|---|---|---|---|
| `hubspot_deal_id` | string | Yes | Digits only, unique |
| `client_name` | string | Yes | Not empty |
| `sales_rep` | string | Yes | Not empty |
| `call_date` | string | Yes | `YYYY-MM-DD` |
| `pos_system` | string | Yes | Must be in the list of integrated POS systems |
| `integration_token_received` | boolean | Yes | `true` or `false` |
| `bank_fuc_received` | boolean | Yes | `true` or `false` |
| `hardware_ready_to_ship` | boolean | Yes | `true` or `false` |
| `tpvs` | list of strings | Yes | At least one, no repeats |
| `cash_closing_tpvs` | list of strings | Yes | Every item must also be in `tpvs`, no repeats. Empty means not known yet |
| `call_notes` | string | Yes | At least 30 characters |
| `estimated_go_live` | string or null | No | `YYYY-MM-DD`, not before `call_date` |

Any field not listed here is rejected.

**Integrated POS systems (invented):** `TableFox`, `ServiPoint`, `BarraOS`.

**Secrets:** the file only says whether the token and the FUC were received. Their values must never be in the file, the notes, the logs or Airtable.

**Cash closings (cierres de caja):** a restaurant can have many TPVs, but it closes the till on only some of them. Payments must be registered on those TPVs so that the end-of-day reconciliation is correct.

### Valid input

```json
{
  "hubspot_deal_id": "9000000001",
  "client_name": "Casa Lumbre",
  "sales_rep": "Clara",
  "call_date": "2026-12-14",
  "pos_system": "TableFox",
  "integration_token_received": true,
  "bank_fuc_received": true,
  "hardware_ready_to_ship": true,
  "tpvs": ["TPV-01", "TPV-02", "TPV-03"],
  "cash_closing_tpvs": ["TPV-01", "TPV-03"],
  "estimated_go_live": "2027-01-18",
  "call_notes": "The TableFox integration does not sync discounts and they use them every day. Menu in the POS has no categories, all items are in one list. Clara will ask the owner to reorganise it. Wifi is fine in the dining room and the terrace. Someone has to send the owner the list of missing features."
}
```

### Invalid input

```json
{
  "hubspot_deal_id": "9000000002",
  "client_name": "Bar Nube",
  "sales_rep": "Clara",
  "call_date": "2026-12-14",
  "pos_system": "OldTill",
  "integration_token_received": "yes",
  "bank_fuc_received": true,
  "hardware_ready_to_ship": true,
  "tpvs": ["TPV-01", "TPV-02"],
  "cash_closing_tpvs": ["TPV-05"]
}
```

Rejected for four reasons: `OldTill` is not an integrated POS, `integration_token_received` is not a boolean, `TPV-05` is not in `tpvs`, and `call_notes` is missing. The LLM is not called.

## 2. LLM contract

- **Task:** extract blockers and tasks from the call notes. Nothing else.
- **Context received:** `call_notes` only.
- **Output:** one JSON object with exactly the fields below. Descriptions are in English. Evidence stays in the original language.

| Field | Type | Allowed values |
|---|---|---|
| `checks` | object | Exactly the four keys listed below |
| `checks.*.status` | string | `blocker`, `no_issue`, `not_mentioned` |
| `checks.*.description` | string or null | One short sentence if `blocker`, otherwise `null` |
| `checks.*.evidence` | string or null | Exact quote if `blocker` or `no_issue`, otherwise `null` |
| `other_blockers` | list | May be empty |
| `other_blockers[].description` | string | One short sentence |
| `other_blockers[].evidence` | string | Exact quote from the notes |
| `tasks` | list | May be empty |
| `tasks[].description` | string | One short sentence |
| `tasks[].owner` | string or null | Name as written in the notes |
| `tasks[].evidence` | string | Exact quote from the notes |

| Check | It is a blocker when |
|---|---|
| `pos_integration_gap` | The integration is only partial, or lacks a feature the client needs |
| `menu_structure` | The menu in the POS does not have the structure our extracts and calls expect |
| `connectivity` | There is no reliable wifi, or the 4G SIM card must be activated |
| `printer_compatibility` | The printer does not support wifi, for example it is USB only, so tickets and comandas cannot print |

### The LLM must not invent

Blockers, tasks, owners, dates, or features of the POS or the printers.
Missing integration token, bank FUC, or hardware is handled by code and must never be listed in `other_blockers`. An action to obtain one of them may still be returned as a task.

### When information is missing

- Topic not in the notes: `status` is `not_mentioned`, and `description` and `evidence` are `null`.
- Task without a named person: `owner` is `null`. "Someone" and "we" are not owners.
- No other blockers or no tasks: return an empty list.

### Valid LLM result

```json
{
  "checks": {
    "pos_integration_gap": {
      "status": "blocker",
      "description": "The integration does not sync discounts, which the client uses daily.",
      "evidence": "The TableFox integration does not sync discounts and they use them every day"
    },
    "menu_structure": {
      "status": "blocker",
      "description": "The menu in the POS has no categories.",
      "evidence": "Menu in the POS has no categories, all items are in one list"
    },
    "connectivity": {
      "status": "no_issue",
      "description": null,
      "evidence": "Wifi is fine in the dining room and the terrace"
    },
    "printer_compatibility": {
      "status": "not_mentioned",
      "description": null,
      "evidence": null
    }
  },
  "other_blockers": [],
  "tasks": [
    {
      "description": "Ask the owner to reorganise the menu.",
      "owner": "Clara",
      "evidence": "Clara will ask the owner to reorganise it"
    },
    {
      "description": "Send the owner the list of missing features.",
      "owner": null,
      "evidence": "Someone has to send the owner the list of missing features"
    }
  ]
}
```

### Checks made by code

Reject the result if it is not valid JSON, a field is missing, a value is not allowed, or an `evidence` quote or `owner` does not appear in `call_notes`. The comparison ignores upper and lower case and extra spaces.

## 3. Output contract

- **Destination system:** Airtable, table `Handoffs`
- **Request:** `POST https://api.airtable.com/v0/{AIRTABLE_BASE_ID}/Handoffs`
- **Authentication:** personal access token from `AIRTABLE_TOKEN`

| Airtable field | Type | Filled from |
|---|---|---|
| `hubspot_deal_id` | Single line text | Input. Links the record to its source |
| `client_name` | Single line text | Input |
| `sales_rep` | Single line text | Input |
| `call_date` | Date | Input |
| `pos_system` | Single line text | Input |
| `cash_closing_tpvs` | Single line text, may be empty | Input |
| `estimated_go_live` | Date, or null if not known | Input |
| `missing_requirements` | Long text, may be empty | Code |
| `blockers` | Long text, may be empty | LLM |
| `tasks` | Long text, may be empty | LLM |
| `handoff_status` | Single select: `Not ready`, `Ready with open points`, `Ready for Phase 1` | Code |
| `phase_1_checklist` | Long text | Code |
| `validation_status` | Single select: `Unvalidated`, `Validated` | Code always sends `Unvalidated` |

### Status rules set by code

Apply the first rule that matches:

1. `Not ready`: the integration token, the bank FUC or the hardware is missing. Phase 1 cannot start.
2. `Ready with open points`: there is a blocker, a check is `not_mentioned`, a task has no owner, or `cash_closing_tpvs` is empty.
3. `Ready for Phase 1`: none of the above.

### Phase 1 checklist rules

The checklist contains, in this order:

1. The cash closing TPVs to confirm, or to find out if they are not known.
2. One line per blocker.
3. One line per check that was not mentioned.
4. The estimated go-live date to confirm, or to set if it is empty. It is only an estimate until the technical part is validated.

Only a person changes `validation_status` to `Validated`, in Airtable, after Phase 1.

### Valid output

```json
{
  "fields": {
    "hubspot_deal_id": "9000000001",
    "client_name": "Casa Lumbre",
    "sales_rep": "Clara",
    "call_date": "2026-12-14",
    "pos_system": "TableFox",
    "cash_closing_tpvs": "TPV-01, TPV-03",
    "estimated_go_live": "2027-01-18",
    "missing_requirements": "",
    "blockers": "[pos_integration_gap] The integration does not sync discounts, which the client uses daily.\n[menu_structure] The menu in the POS has no categories.",
    "tasks": "Ask the owner to reorganise the menu. (Owner: Clara)\nSend the owner the list of missing features. (Owner: MISSING)",
    "handoff_status": "Ready with open points",
    "phase_1_checklist": "Confirm cash closing TPVs: TPV-01, TPV-03\nResolve: The integration does not sync discounts, which the client uses daily.\nResolve: The menu in the POS has no categories.\nAsk about: printer_compatibility\nConfirm go-live date: 2027-01-18",
    "validation_status": "Unvalidated"
  }
}
```

### Rejected output

```json
{
  "fields": {
    "hubspot_deal_id": "9000000001",
    "client_name": "Casa Lumbre",
    "handoff_status": "Almost ready",
    "validation_status": "Validated"
  }
}
```

Rejected because required fields are missing, `Almost ready` is not an allowed value, and code may not send `Validated`. Nothing is sent to Airtable.

## 4. Failure handling

| Case | Response | Sent to Airtable? |
|---|---|---|
| Missing required input field | Stop and name the field | No |
| Invalid input type or value | Stop and name the field and the rule | No |
| LLM response is not valid JSON | Retry once, then stop | No |
| LLM response misses a required field or breaks another rule | Retry once, then stop | No |
| Airtable API failure | On 429, 5xx or timeout: wait, check that the deal was not already saved, then retry up to 2 times. On other errors: stop | Only if a retry succeeds |
| Duplicate `hubspot_deal_id` | Skip and show the existing record ID | No |

A missing token, FUC or hardware is **not** a failure. The handoff is valid, so it is saved as `Not ready` and lists what is missing. When the item arrives, a person updates the record in Airtable.

## 5. Evidence and traceability

Each run saves `evidence/{hubspot_deal_id}_{timestamp}.json` with the input, the LLM response, the validation result, and the Airtable response with its record ID. API keys and tokens are never saved.
