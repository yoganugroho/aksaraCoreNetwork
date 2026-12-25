# Glossary

The words this project uses for its own ideas. Meanings only; how things are built is in the code and `docs/`.

**Handling Editor**: a member of the journal's staff assigned to a manuscript and not since removed. An author of the manuscript is never treated as one, even if assigned.
_Avoid_: assigned editor, manuscript editor

**Manuscript Action**: something a person does to a manuscript that only certain roles may do, and often only in certain states, such as recommending a decision or approving a proof.
_Avoid_: permission, guard

**Review Run**: one AI review of one manuscript, from the request to its comments or its failure. A run that hits a temporary error and starts again is still the same run.
_Avoid_: AI job, review job

**Domain Framework**: a named list of criteria for one field, written by a user and picked for a Review Run of their own manuscript.
_Avoid_: checklist, rubric

**Queued Task**: work for the background worker, saved together with the change that asks for it, so that either both happen or neither does.
_Avoid_: background job, message
