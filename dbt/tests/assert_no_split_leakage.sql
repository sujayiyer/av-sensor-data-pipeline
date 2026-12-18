-- Fails the build when any scene or frame appears in more than one split.
select * from {{ ref('split_leakage_check') }}
