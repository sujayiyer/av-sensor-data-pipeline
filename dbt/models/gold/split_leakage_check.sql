-- One row per leak. Empty means the splits are clean; a dbt test fails the build otherwise.
--   scene_in_multiple_splits : the same scene is assigned to more than one split
--   frame_in_multiple_splits : byte-identical LiDAR sweeps (same SHA-256) appear in frames of
--                              different splits, i.e. the same frame was copied across splits
-- Content-based matching catches duplicates that ID-based checks miss (re-exported files get new
-- tokens but keep their bytes).
with scene_leaks as (
    select
        'scene_in_multiple_splits' as leak_type,
        scene_name as entity_id,
        count(distinct split) as n_splits,
        string_agg(distinct split, ', ' order by split) as splits,
        scene_name as scenes
    from {{ source('silver', 'scene_splits') }}
    group by scene_name
    having count(distinct split) > 1
),

frame_leaks as (
    select
        'frame_in_multiple_splits' as leak_type,
        p.checksum_sha256 as entity_id,
        count(distinct f.split) as n_splits,
        string_agg(distinct f.split, ', ' order by f.split) as splits,
        string_agg(distinct f.scene_name, ', ' order by f.scene_name) as scenes
    from {{ source('silver', 'point_cloud_files') }} p
    join {{ ref('frame_context') }} f on f.lidar_file_key = p.lidar_file_key
    where f.split not in ('conflict', 'unassigned')
    group by p.checksum_sha256
    having count(distinct f.split) > 1
)

select * from scene_leaks
union all
select * from frame_leaks
order by leak_type, entity_id
