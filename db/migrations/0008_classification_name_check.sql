-- Names of targets and document types: the same form as the API and the screen (`[a-z0-9][a-z0-9-]{0,39}`).
-- 0001 also allowed `_` anywhere and a leading `-`. The screen rejects the whole GET /targets (or GET /doc-types) list when one
-- name does not fit, and GET /documents reports the documents of such a target or type as unclassified.
-- Not additive: it replaces the CHECK on document_targets.name and document_types.name (documents.target / doc_type follow through
-- their foreign keys). No row is changed.
-- If a name that does not fit is already registered, this stops with the number of such rows per table and changes nothing
-- (the names themselves are not printed). It is one statement on purpose, so that also holds when the file is fed to psql by hand.
DO $$
DECLARE
  bad_targets bigint;
  bad_types   bigint;
BEGIN
  SELECT count(*) INTO bad_targets FROM document_targets WHERE name !~ '^[a-z0-9][a-z0-9-]{0,39}$';
  SELECT count(*) INTO bad_types FROM document_types WHERE name !~ '^[a-z0-9][a-z0-9-]{0,39}$';
  IF bad_targets > 0 OR bad_types > 0 THEN
    RAISE EXCEPTION 'names that do not fit [a-z0-9][a-z0-9-]{0,39} -- document_targets: % row(s), document_types: % row(s). Nothing was changed; fix the names first.',
      bad_targets, bad_types USING ERRCODE = 'check_violation';
  END IF;
  ALTER TABLE document_targets
    DROP CONSTRAINT document_targets_name_check,
    ADD CONSTRAINT document_targets_name_check CHECK (name ~ '^[a-z0-9][a-z0-9-]{0,39}$');
  ALTER TABLE document_types
    DROP CONSTRAINT document_types_name_check,
    ADD CONSTRAINT document_types_name_check CHECK (name ~ '^[a-z0-9][a-z0-9-]{0,39}$');
END
$$;
