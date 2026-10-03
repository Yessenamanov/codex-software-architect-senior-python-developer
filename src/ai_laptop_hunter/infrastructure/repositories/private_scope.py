"""One current private-source seller gate, shared by decision consumers.

Queries use advertisement alias ``a`` and seller alias ``s``. Historical automatic
classification remains untouched; deliberate owner decisions retain precedence.
"""

PRIVATE_SELLER_ELIGIBILITY_SQL = """CASE
    WHEN s.whitelist_status = 1 THEN 'eligible'
    WHEN s.blacklist_status = 1
      OR (s.internal_id IS NULL AND a.eligibility_status = 'filtered_blacklist')
        THEN 'filtered_blacklist'
    ELSE 'eligible' END"""

PRIVATE_SELLER_ALLOWED_SQL = f"({PRIVATE_SELLER_ELIGIBILITY_SQL}) = 'eligible'"

CURRENT_SELLER_ELIGIBILITY_SQL = f"""CASE WHEN m.source_scope = 'private_verified'
    THEN {PRIVATE_SELLER_ELIGIBILITY_SQL} ELSE a.eligibility_status END"""
CURRENT_SELLER_ALLOWED_SQL = (
    f"({CURRENT_SELLER_ELIGIBILITY_SQL}) IN ('eligible', 'unknown_seller')"
)
