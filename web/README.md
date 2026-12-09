# Recipient preference fix — review copy only

Original website and UI owner: Serena Chan. This audit adds a focused fix and regression evidence; it does not change the recommendation algorithm, deploy the site, or alter the shared repository.

## Failure

The event editor uses `name="interests"` for both the recipient field and every clue. `form.elements.namedItem("interests")` therefore resolves a list, so setting `.value` does not update the recipient text input. `Object.fromEntries(new FormData(form))` also uses the last clue's interests for the recipient.

## Change

Rename the clue input to `clue_interests`, while mapping edits back to `editing.clues[index].interests`. Remove this UI-only field before building the request payload; nested clue interests keep their original shape. The two model concepts remain separate. See `recipient-preferences.patch`; `app.js` is a complete isolated frontend copy for review.

## Validation

The same seven browser regression checks run against the downloaded deployed frontend and the isolated patch: original 3/7; patched 7/7. Checks cover recipient serialization, saved-interest restore, clearing recipient fields without clearing clues, editing a clue, updating a saved profile, and deleting it. JavaScript syntax check passed.

This is a frontend regression harness with an empty local catalog. It does not validate backend create/edit behavior, production deployment, data migrations, concurrent writes, or account-level personalization. Backend integration testing remains necessary even though the UI-only renamed field is removed before submission.

## Reproduce safely

In the evidence package root, run `python3 build/local_test_server.py`. Open `http://127.0.0.1:8767/original#section=host` and then `http://127.0.0.1:8767/patched#section=host`. The page prints all seven assertions and actual values. The harness serves local copies and does not send requests to the production API. Stop with Ctrl+C.

For a real integration, apply the small diff to an independent branch after comparing the current upstream file. Verify create → reload → edit with a recipient interest different from every clue, then save/load/clear/delete. Review with Serena before deployment. No production deployment or submission was performed in this audit.
