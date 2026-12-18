-- Every data-quality check of the run in one table: silver checks (pandera schemas, cascades,
-- checksum stability) from Python, plus dataset-level checks computed here in SQL.
-- status: pass | fail (rows were quarantined / build-blocking) | warn (informational signal).
with silver_checks as (
    select layer, table_name, check_name, rows_checked, rows_failed, status
    from {{ source('silver', 'python_checks') }}
),

scene_frames as (
    select s.name, s.n_frames, count(f.frame_id) as actual_frames
    from {{ source('silver', 'scenes') }} s
    left join {{ source('silver', 'frames') }} f on f.scene_id = s.scene_id
    group by s.name, s.n_frames
),

gold_checks as (
    select
        'gold' as layer, 'scenes' as table_name, 'split_leakage' as check_name,
        (select count(*) from {{ source('silver', 'scenes') }}) as rows_checked,
        (select count(*) from {{ ref('split_leakage_check') }}) as rows_failed,
        'fail' as status_if_failed
    union all
    select
        'gold', 'scenes', 'frame_count_matches_loader',
        (select count(*) from scene_frames),
        (select count(*) from scene_frames where n_frames != actual_frames),
        'fail'
    union all
    select
        'gold', 'scenes', 'scene_has_exactly_one_split',
        (select count(distinct scene_id) from {{ ref('frame_context') }}),
        (select count(distinct scene_id) from {{ ref('frame_context') }}
            where split in ('conflict', 'unassigned')),
        'fail'
    union all
    select
        'gold', 'annotations', 'lidar_pts_at_least_{{ var("sparse_box_max_points") }}',
        (select count(*) from {{ source('silver', 'annotations') }}),
        (select count(*) from {{ ref('sparse_boxes') }}),
        'warn'
    union all
    select
        'gold', 'point_cloud_files', 'n_points_not_outlier',
        (select count(*) from {{ ref('points_per_frame') }}),
        (select count(*) from {{ ref('points_per_frame') }} where is_outlier),
        'warn'
)

select * from silver_checks
union all
select
    layer, table_name, check_name, rows_checked, rows_failed,
    case when rows_failed = 0 then 'pass' else status_if_failed end as status
from gold_checks
order by layer desc, table_name, check_name
