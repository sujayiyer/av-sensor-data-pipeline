-- How many boxes (and distinct tracked objects) of each class per split and scene.
-- share_of_split shows class imbalance; compare train vs val to spot distribution shift.
with boxes as (
    select a.annotation_id, a.instance_id, a.category, c.super_category, f.split, f.scene_name
    from {{ source('silver', 'annotations') }} a
    join {{ ref('frame_context') }} f on f.frame_id = a.frame_id
    join {{ source('silver', 'categories') }} c on c.name = a.category
)

select
    split,
    scene_name,
    category,
    super_category,
    count(*) as n_boxes,
    count(distinct instance_id) as n_instances,
    round(count(*) / sum(count(*)) over (partition by split), 4) as share_of_split
from boxes
group by split, scene_name, category, super_category
order by split, scene_name, n_boxes desc, category
