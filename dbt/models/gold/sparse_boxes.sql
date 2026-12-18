-- Boxes with very few LiDAR points: a labeling-quality signal. Such boxes are hard to verify,
-- often occluded or far away, and are candidates for review or for exclusion from training.
select
    a.annotation_id,
    a.frame_id,
    f.scene_name,
    f.split,
    a.category,
    a.num_lidar_pts,
    a.visibility,
    round(a.distance_to_ego_m, 1) as distance_to_ego_m
from {{ source('silver', 'annotations') }} a
join {{ ref('frame_context') }} f on f.frame_id = a.frame_id
where a.num_lidar_pts < {{ var('sparse_box_max_points') }}
order by a.num_lidar_pts, f.scene_name, a.annotation_id
