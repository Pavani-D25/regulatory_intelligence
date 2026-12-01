-- 0029: WTO ePing, Malaysia's TBT notifications (regtrack/sources/wto_eping.py, the collector of 0027's Thailand
-- source, now one per member: regtrack/pipeline/wto.py MEMBERS). Malaysia (ePing country C458, symbols
-- G/TBT/N/MYS/...) notifies ~330 TBT measures; only the vehicle-related ones are downloaded, read like Thailand's
-- (WTO_TBT_NOTIFICATION: identity = the WTO symbol). Its 7 JPJ / DOE pages only grow when those pages are edited;
-- ePing adds each new notification (engine oil for motor vehicles, tyres, fuels, ...) as it is circulated.

INSERT INTO sources (region_id, authority_id, code, name, base_url, is_active, sync_frequency_minutes)
  SELECT r.id, NULL, 'MY_EPING_TBT', 'WTO ePing: TBT notifications of Malaysia',
         'https://eping.wto.org/en/Search/Index', true, 360
  FROM regions r WHERE r.code = 'MY'
ON CONFLICT (code) DO NOTHING;

INSERT INTO document_classes (region_id, code, doc_type, doc_role, sub_type)
  SELECT (SELECT id FROM regions WHERE code = 'MY'), 'WTO_TBT_NOTIFICATION', 'REGULATION', NULL, NULL
ON CONFLICT DO NOTHING;
