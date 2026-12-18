-- Every scene with frames must belong to exactly one split.
select distinct scene_name, split
from {{ ref('frame_context') }}
where split in ('conflict', 'unassigned')
