"""15 extra English -> JSON compiler cases, expected bodies computed by hand from the RL.

Usage: from compiler_cases_extra import EXTRA  ->  [(id, text, expected_body), ...]
"""
from test_compiler import L, case

EXTRA = [
    # RL §2 f.agents_90m: "Number of different values of event.agent_id ... among the earlier MFS cash-outs ...
    #   of the same account ... 90 minutes ... The current event also counts if it qualifies."
    # RL §1.7: gte "X or more", "at least X"; freeze "and freeze the account"; stop "don't check any further rules".
    ("x01_cashout_agents",
     "Decline it as mule activity and freeze the account, and don't check any further rules, if both this account's "
     "MFS cash-outs in the 90 minutes before this event, counting this one, were paid by 3 or more different MFS "
     "agents, and the amount is at least 20000 Taka.",
     case({"all": [L("f.agents_90m", "gte", 3), L("event.amount", "gte", 20000)]},
          "DECLINE", "MULE_ACTIVITY", True, True)),

    # RL §2 f.cash_count_60m: "earlier MFS cash-outs ... of the same customer (customer.id) ... 60 minutes";
    # f.cash_max_45m: "Largest event.amount among the earlier MFS cash-outs ... same account ... 45 minutes".
    # RL §1.7: gt "more than X"; "either ... or ..." -> any.
    ("x02_cash_count_or_max",
     "If either the customer has made more than 2 MFS cash-outs in the 60 minutes before this one, or the largest "
     "MFS cash-out from this account in the 45 minutes before this one was 25000 Taka or more, hold it for the "
     "analysts as mule activity and keep checking the rest.",
     case({"any": [L("f.cash_count_60m", "gt", 2), L("f.cash_max_45m", "gte", 25000)]},
          "HOLD", "MULE_ACTIVITY", False, False)),

    # RL §2 f.cashouts_10m (same account, 10 min, current not counted); f.last_out_memo: "event.memo of the latest
    # earlier event among the transfers or MFS cash-outs ... of the same account".
    # RL §1.7 contains_any: "contains any of these, ignoring case: ..."; plain equality -> eq.
    ("x03_cashouts_eq_last_out_memo_banglish",
     'Hold it as a social engineering scam and keep checking the rest when both the number of MFS cash-outs from '
     'this account in the 10 minutes before this one equals 2, and the memo of this account\'s latest earlier '
     'transfer or MFS cash-out contains any of these, ignoring case: "taka pathao", "bKash koro", "jaldi".',
     case({"all": [L("f.cashouts_10m", "eq", 2),
                   L("f.last_out_memo", "contains_any", ["taka pathao", "bKash koro", "jaldi"])]},
          "HOLD", "SOCIAL_ENGINEERING_SCAM", False, False)),

    # RL §2 f.small_card_10m: "card payments ... same card ... whose event.amount is at most 100 ... 10 minutes";
    # f.card_max_30m: "Largest event.amount among the earlier card payments ... same card ... 30 minutes".
    # RL §1.7: lt "less than X"; gt "more than X"; "all of these" -> all.
    ("x04_card_testing_small_cards",
     "Decline it as card testing, freeze the account, and don't check any further rules when all of these hold: "
     "this card has had at least 4 card payments of 100 Taka or less in the 10 minutes before this one; the largest "
     "card payment on this card in the 30 minutes before this one is less than 50 Taka; and the amount is more "
     "than 5000 Taka.",
     case({"all": [L("f.small_card_10m", "gte", 4), L("f.card_max_30m", "lt", 50), L("event.amount", "gt", 5000)]},
          "DECLINE", "CARD_TESTING", True, True)),

    # RL §2 f.card_max_120m: "... 120 minutes ... The current event also counts if it qualifies."
    # event.entry_mode: "ONLINE or POS"; RL §1.7: entry modes "may be said in plain words that fit exactly one value".
    # Outcome-last, approve with NONE ("with no fraud reason").
    ("x05_pos_card_max_incl",
     "If both the card was used at a point of sale and the largest card payment on this card in the 120 minutes "
     "before this event, including this one, is 80000 Taka or more, approve it with no fraud reason and keep "
     "checking the rest.",
     case({"all": [L("event.entry_mode", "eq", "POS"), L("f.card_max_120m", "gte", 80000)]},
          "APPROVE", "NONE", False, False)),

    # RL §2 f.card_txn_15m (same card, 15 min); event.merchant.category quoted exactly (RL §1.7 open text values).
    # RL §1.7: "in one sentence or two"; "is one of" -> in, every element in order.
    ("x06_two_sentences_card_txn_category",
     'The card has had 2 or more card payments in the 15 minutes before this one, and the merchant\'s category is '
     'one of these: "JEWELLERY", "ELECTRONICS". When both of those are true, hold it as card testing and keep '
     'checking the rest.',
     case({"all": [L("f.card_txn_15m", "gte", 2), L("event.merchant.category", "in", ["JEWELLERY", "ELECTRONICS"])]},
          "HOLD", "CARD_TESTING", False, False)),

    # RL §2 f.mins_since_device_change (same customer); f.devices_60m: "different values of event.device_id among the
    # earlier logins ... same customer ... 60 minutes"; f.dev_big_60m: "transfers or MFS cash-outs ... same device
    # ... whose event.amount is at least 10000 ... 60 minutes". "three things" -> all.
    ("x07_device_takeover",
     "Decline it as an account takeover and freeze the account when three things come together: the customer's "
     "latest device change was 30 minutes ago or less; the customer has logged in from 2 or more different devices "
     "in the 60 minutes before this event; and this device has already been used for at least 1 transfer or MFS "
     "cash-out of 10000 Taka or more in the 60 minutes before this one. Then don't check any further rules.",
     case({"all": [L("f.mins_since_device_change", "lte", 30), L("f.devices_60m", "gte", 2),
                   L("f.dev_big_60m", "gte", 1)]},
          "DECLINE", "ACCOUNT_TAKEOVER", True, True)),

    # RL §2 f.dev_people_60m: "different values of event.customer.id among the earlier logins or transfers ... same
    # device ... 60 minutes"; f.dev_fail_30m: "earlier logins ... same device whose event.success equals false ... 30".
    ("x08_shared_device_mule",
     "Hold it for the analysts as mule activity, and keep checking the rest, if either the number of different "
     "customers who logged in or made transfers on this device in the 60 minutes before this event is more than 3, "
     "or this device has had at least 5 failed logins in the 30 minutes before this one.",
     case({"any": [L("f.dev_people_60m", "gt", 3), L("f.dev_fail_30m", "gte", 5)]},
          "HOLD", "MULE_ACTIVITY", False, False)),

    # RL §2 f.cp_senders_30m: "different values of event.account_id among the earlier transfers ... of the same payee
    # account ... 30 minutes ... The current event also counts"; counterparty.mins_since_beneficiary_add (built-in).
    ("x09_payee_senders_new_beneficiary",
     "If both the number of different accounts that sent transfers to this payee account in the 30 minutes before "
     "this event, counting this one, is 4 or more, and the customer added this payee as a beneficiary less than 15 "
     "minutes ago, decline it as mule activity, freeze the account and don't check any further rules.",
     case({"all": [L("f.cp_senders_30m", "gte", 4), L("counterparty.mins_since_beneficiary_add", "lt", 15)]},
          "DECLINE", "MULE_ACTIVITY", True, True)),

    # RL §2 f.out_new_sum_90m: "Sum of event.amount over the earlier transfers ... whose
    # event.counterparty.first_seen is missing or null ... 90 minutes"; f.payers_60m: "... same payee account ...
    # 60 minutes ... The current event does not count."; f.bills_20m: "earlier bill payments ... same account ... 20".
    # RL §1.7: lte "no more than X".
    ("x10_new_payee_sum_payers_bills",
     "Hold it for the analysts as a social engineering scam and keep checking the rest when all of these hold: this "
     "account has sent 100000 Taka or more in transfers to payees it had never paid before in the 90 minutes before "
     "this one; at least 5 different accounts sent transfers to this payee account in the 60 minutes before this "
     "one, not counting this one; and this account has paid no more than 1 bill in the 20 minutes before this one.",
     case({"all": [L("f.out_new_sum_90m", "gte", 100000), L("f.payers_60m", "gte", 5), L("f.bills_20m", "lte", 1)]},
          "HOLD", "SOCIAL_ENGINEERING_SCAM", False, False)),

    # RL §2 f.failed_25m; f.mins_since_login ("logins ... whose event.success equals true");
    # f.mins_since_fail ("... equals false"). RL §1.7: not "it is not the case that ...", said once over the whole
    # group it covers -> {"not": {"any": [...]}}.
    ("x11_not_over_either_logins",
     "Decline it as an account takeover and don't check any further rules if both the customer has failed to log in "
     "3 or more times in the 25 minutes before this event, and it is not the case that either the customer's latest "
     "successful login was 10 minutes ago or less or the customer's latest failed login was more than 60 minutes ago.",
     case({"all": [L("f.failed_25m", "gte", 3),
                   {"not": {"any": [L("f.mins_since_login", "lte", 10), L("f.mins_since_fail", "gt", 60)]}}]},
          "DECLINE", "ACCOUNT_TAKEOVER", False, True)),

    # RL §2 f.last_reset_method: "event.method of the latest earlier event among the password resets ... same
    # customer"; f.mins_since_reset. RL §1.7: reset methods "in double quotes, exactly"; rails in plain words
    # ("sent by RTGS"). Outcome first, stop in a second sentence (as Night 0 R-2 R-ATO-02).
    ("x12_password_reset_call_center_rtgs",
     'Decline it as an account takeover and freeze the account when all of these hold: the customer\'s latest '
     'password reset was done by "CALL_CENTER"; that password reset was 120 minutes ago or less; and the transfer '
     'was sent by RTGS. Once that matches, don\'t check any further rules.',
     case({"all": [L("f.last_reset_method", "eq", "CALL_CENTER"), L("f.mins_since_reset", "lte", 120),
                   L("event.rail", "eq", "RTGS")]},
          "DECLINE", "ACCOUNT_TAKEOVER", True, True)),

    # RL §1.7: age bands in plain words: "aged 60 or more" for "60+" -> event.customer.age_band eq "60+";
    # is_missing: "is missing or null"; f.mins_since_sim_swap.
    ("x13_elderly_sim_swap_memo_missing",
     "Hold it for the analysts as a social engineering scam and keep checking the rest when three things are true: "
     "the customer is aged 60 or more, the customer's SIM was swapped 1440 minutes ago or less, and the memo is "
     "missing or null.",
     case({"all": [L("event.customer.age_band", "eq", "60+"), L("f.mins_since_sim_swap", "lte", 1440),
                   L("event.memo", "is_missing")]},
          "HOLD", "SOCIAL_ENGINEERING_SCAM", False, False)),

    # RL §1.7 Types: 'When a value's type differs from what the fact holds, the type is named: "the number 1",
    # "the string "7000""' -> kept as stated (RL §1.4: such leaves never match). neq: "is something other than";
    # segments in plain words ("business" -> BUSINESS).
    ("x14_typed_values_segment_neq",
     'Decline it with no fraud reason and keep checking the rest if all of these hold: the amount is equal to the '
     'string "50000"; the customer\'s segment is something other than business; and whether this event was made in '
     'the customer\'s home place equals the number 1.',
     case({"all": [L("event.amount", "eq", "50000"), L("event.customer.segment", "neq", "BUSINESS"),
                   L("txn.geo_is_home", "eq", 1)]},
          "DECLINE", "NONE", False, False)),

    # RL §1.6 item 5: "A rule that mentions something the table does not define (a risk score, ...) reads a missing
    # fact." -> project convention "undefined.<snake_name>" (compiler_prompt.md Part 4 rule 4).
    # event.customer.last_active_days; f.last_memo: "event.memo of the latest earlier event among the transfers ...
    # of the same account". Dormant reactivation.
    ("x15_dormant_last_memo_undefined_score",
     'Decline it as a dormant reactivation, freeze the account, and don\'t check any further rules, when all of '
     'these hold: the customer was last active 180 days or more before tonight; the memo of this account\'s latest '
     'earlier transfer contains any of these, ignoring case: "ammu", "hospital", "taka lagbe"; and the customer\'s '
     'credit score is less than 300.',
     case({"all": [L("event.customer.last_active_days", "gte", 180),
                   L("f.last_memo", "contains_any", ["ammu", "hospital", "taka lagbe"]),
                   L("undefined.credit_score", "lt", 300)]},
          "DECLINE", "DORMANT_REACTIVATION", True, True)),
]

assert len(EXTRA) == 15
