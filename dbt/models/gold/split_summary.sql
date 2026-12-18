-- One row per split: size, class coverage, data-quality signals and leakage status.
with leaky_splits as (
    select distinct trim(unnest(string_split(splits, ','))) as split
    from {{ ref('split_leakage_check') }}
),

frames as (
    select split, count(distinct scene_id) as n_scenes, count(*) as n_frames
    from {{ ref('frame_context') }}
    group by split
),

boxes as (
    select
        f.split,
        count(*) as n_boxes,
        count(distinct a.category) as n_classes,
        count(*) filter (where a.num_lidar_pts < {{ var('sparse_box_max_points') }}) as n_sparse_boxes
    from {{ source('silver', 'annotations') }} a
    join {{ ref('frame_context') }} f on f.frame_id = a.frame_id
    group by f.split
)

select
    frames.split,
    frames.n_scenes,
    frames.n_frames,
    coalesce(boxes.n_boxes, 0) as n_boxes,
    coalesce(boxes.n_classes, 0) as n_classes,
    coalesce(boxes.n_sparse_boxes, 0) as n_sparse_boxes,
    case when leaky_splits.split is null then 'clean' else 'LEAK' end as leakage_status
from frames
left join boxes using (split)
left join leaky_splits using (split)
order by frames.split
