"""
The reviewer pool connection (SPEC-pool-connector): a journal on this install
posts review jobs to Aksara Reviewer Network (ARN), confirms a pool reviewer,
and gets a normal `peer-review` invitation once ARN says the job is funded.
It holds no money. Behind `feature_reviewer_pool`.

ARN's contract is aksaraReviewerNetwork/docs/specs/pool-api.yaml.
"""
