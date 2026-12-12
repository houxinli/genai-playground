# Corpus import implementation plan
Spec: ../specs/10-corpus-provenance.md
Execution: native inline; user opted out of repeated confirmation. Audit agents read only; one final independent reviewer.
Base: source8beceff (stacked on deployed Studio); host6114b4f.

### Task 1: Current-only export and provenance
- Add studio/corpus.py export_corpus(root: Path, output: Path)->dict and CLI export; read exact current only using existing legacy validators; collection-selected conflicts; source-only fallback.
- Add studio/provenance.py schema1 validation/summary; retain selected attestation records and per-body/meta mapping, explicit unknowns/date semantics.
- RED tests: syntheticcurrentmissingparent is usable; selectedpublicationwins; no-current sourceonly; unknownmodel not executor; multiattestation preservation; invaliddigest rejected; originalbytes unchanged.
- GREEN full Studio suite; commit module/spec/taskstate.

### Task 2: Version/UI and safe install
- Extend version creation with optionalprovenance; preserve manual/partial lineage; enrich newAPI promptbinding/runmetadata; expose summary and protected JSON download. Package manifests keep trace.
- Add corpus stage/install CLI: copy existinglibrary, merge onlynew andidenticalbootstrap docs, preservemanual, fingerprint CAS, recoveryrecord/rollback. Build beforewriterstop.
- RED tests forpreservation/replay/failedinstall, manualandpartiallineage, promptchangecheckpoint, summary/download endpoint andbrowserlabels.
- GREEN Studio/legacy suites, syntheticbrowser; commit.

### Task 3: Deploy and import
- Sync pinnedvendor on hostbranch; update module/runbook docs andnewprojectupdate.
- Review newdelta, fixmaterialfindings; fullhostCI profile RUN_XIANGQI_CORE=false; pushsource/hostPRs, promote through stricttranslation-onlyscript.
- Export realfullcorpus and sourcefingerprints; stageprivateVPSbundle; validatecounts; backup, quiesceStudioonly, install, restart, liveauthandcounts, comparelegacyfingerprint.
- Record truthfulcoverage andunresolvedsource/model data.

### Task 4: Pixiv authors
- Browse3newJapaneseoriginalauthors afterfullcorpusinstalled; verifymetadata/access; fetch1–3works each through authorizeddownload/read path.
- Import sourceonlywithlinks; verifydistinctauthors/works andnooverwrite; reportrealcounts andready/untranslatedstatus.
- Finalverification/taskstatecomplete; noexternalmodelspend this task.

Review focus: confusingeditor/source dates with model completion; attestationmulti-source; chosenbodyindex vsmetadataordinal; conflict/manualpreservation; candidatehashvalidation; directoryswitch recovery; secretfilesexcluded; largeprovenance not senton everypage; mainAPIneverrecreated.
