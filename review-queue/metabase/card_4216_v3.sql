-- Metabase question #4216 "mini assortment export for commercial platform" (database 2, MySQL), v3 (16 Dec 2026).
-- v3 change: the bale filter matched 'باله' inside other words (e.g. 'بالهواء' = 'by air'), dropping real products
-- such as AFUFC, AFUF2 and AFTTV. Bales are now matched as a whole word in the name, or by the bale grade code
-- (TERA..TERD) in the SKU, which also catches bale names written without a space (e.g. 'رافبالة C').
-- v3 also includes clothing (category 1, ملابس), agreed with Ahmed on 16 Dec 2026.
-- Synced hourly into Supabase public.metabase_assortment_export by the edge function metabase-assortment-refresh.
-- Changes from v1 (card_4216_v1.sql):
--   1. Products without a row in analytics.product_image are no longer dropped. The photo is now the first image in
--      products.Multimedia (the app's current photos; analytics.product_image has dead links for some products),
--      falling back to analytics.product_image. media_keys lists all of the product's photo/video keys
--      (photo URL = https://prod-media.fedshi.com/<key>), so the photo fingerprint job can try another photo.
--   2. main_image_link is a plain https://prod-media.fedshi.com/... URL (the Cloudflare wrapper with unfilled
--      ${...} placeholders is removed, it did not load anywhere).
--   3. First-30-day orders start from the AFS date, or from the product's first gross order when AFS is missing.
--      When neither exists the value is NULL (unknown) instead of 0, so the Supply Gate does not read
--      "never measured" as "sold badly". The start date is returned as sales_start_date.
--   4. Products without a sourcing price are kept (sourcing_price is NULL for them).
WITH temp_inventory AS (
    SELECT v.ProductID, SUM(v.Inventory) AS Inventory
    FROM variants v
    WHERE v.FakeDelete = 0
    GROUP BY v.ProductID
),

gross_orders AS (
    SELECT DISTINCT v.ProductID, o.ID AS OrderID, o.CreatedAt
    FROM variants v
    JOIN order_items oi ON oi.VariantID = v.ID
    JOIN orders o ON o.ID = oi.OrderID
    JOIN vw_orders_is_net won ON won.OrderID = o.ID
    WHERE o.FakeDelete = 0
      AND won.isGross = 1
      AND o.type = 'order'
),

temp_all_time_orders AS (
    SELECT ProductID, COUNT(DISTINCT OrderID) AS TotalOrdersCount, MIN(CreatedAt) AS FirstOrderAt
    FROM gross_orders
    GROUP BY ProductID
),

sales_start AS (
    SELECT p.ID AS ProductID, COALESCE(MIN(afs.AFS), MAX(ato.FirstOrderAt)) AS StartAt
    FROM products p
    LEFT JOIN analytics.afs_report afs ON afs.FID = p.FID AND afs.AFS IS NOT NULL
    LEFT JOIN temp_all_time_orders ato ON ato.ProductID = p.ID
    WHERE p.FakeDelete = 0
    GROUP BY p.ID
),

temp_orders_first_30_days AS (
    SELECT ss.ProductID, COUNT(DISTINCT g.OrderID) AS orders_first_30_days_of_afs
    FROM sales_start ss
    LEFT JOIN gross_orders g
        ON g.ProductID = ss.ProductID
       AND g.CreatedAt >= ss.StartAt
       AND g.CreatedAt < DATE_ADD(ss.StartAt, INTERVAL 30 DAY)
    WHERE ss.StartAt IS NOT NULL
    GROUP BY ss.ProductID
),

temp_price_supplier_buyer AS (
    SELECT
        v.ProductID,
        MAX(vp.BasePrice) AS sourcing_price,
        MAX(vp.SellingPrice) AS wholesale_price,
        MAX(vp.MinResellingPrice) AS minimum_price,
        MAX(attribute_values_39.Name) AS supplier_code,
        MAX(attribute_values_33.Name) AS buyer
    FROM variants v
    LEFT JOIN variant_prices vp
        ON vp.ID = v.VariantOneTimePriceID
    LEFT JOIN attribute_values AS attribute_values_39
        ON CAST(
            SUBSTRING(
                JSON_UNQUOTE(JSON_EXTRACT(v.AttributesValues, '$."39"')),
                2,
                LENGTH(JSON_UNQUOTE(JSON_EXTRACT(v.AttributesValues, '$."39"'))) - 2
            ) AS SIGNED
        ) = attribute_values_39.ID
    LEFT JOIN attribute_values AS attribute_values_33
        ON CAST(
            SUBSTRING(
                JSON_UNQUOTE(JSON_EXTRACT(v.AttributesValues, '$."33"')),
                2,
                LENGTH(JSON_UNQUOTE(JSON_EXTRACT(v.AttributesValues, '$."33"'))) - 2
            ) AS SIGNED
        ) = attribute_values_33.ID
    WHERE v.FakeDelete = 0
    GROUP BY v.ProductID
),

analytics_images AS (
    SELECT ProductFID,
           CASE WHEN image_url LIKE '%/cdn-cgi/image/%/http%'
                THEN SUBSTRING(image_url, LOCATE('/http', image_url, LOCATE('/cdn-cgi/image/', image_url)) + 1)
                ELSE image_url END AS image_url
    FROM (
        SELECT
            pi.products_fid AS ProductFID,
            pi.image_url,
            ROW_NUMBER() OVER (PARTITION BY pi.products_fid ORDER BY pi.id ASC) AS rn
        FROM analytics.product_image pi
        WHERE pi.image_url IS NOT NULL
          AND pi.image_url != ''
          AND pi.image_url NOT LIKE '%.mp4%'
    ) x
    WHERE x.rn = 1
),

app_images AS (
    SELECT p.ID AS ProductID,
           CONCAT('https://prod-media.fedshi.com/',
                  JSON_UNQUOTE(JSON_EXTRACT(p.Multimedia,
                      REPLACE(JSON_UNQUOTE(JSON_SEARCH(p.Multimedia, 'one', 'image', NULL, '$[*].ContentType')),
                              '.ContentType', '.StorageKey')))) AS image_url,
           CAST(JSON_EXTRACT(p.Multimedia, '$[*].StorageKey') AS CHAR) AS media_keys
    FROM products p
    WHERE p.FakeDelete = 0
      AND JSON_SEARCH(p.Multimedia, 'one', 'image', NULL, '$[*].ContentType') IS NOT NULL
)

SELECT
    p.FID AS product_fid,
    MAX(p.Name) AS product_name,
    p.SKU,
    MAX(p.CreatedAt) AS product_creation_date,
    COALESCE(MAX(api.image_url), MAX(ai.image_url)) AS main_image_link,
    MAX(api.media_keys) AS media_keys,
    MAX(psb.sourcing_price) AS sourcing_price,
    MAX(psb.wholesale_price) AS wholesale_price,
    MAX(psb.minimum_price) AS minimum_price,
    COALESCE(MAX(ato.TotalOrdersCount), 0) AS lifetime_orders,
    CASE WHEN MAX(ss.StartAt) IS NULL THEN NULL
         ELSE COALESCE(MAX(o30.orders_first_30_days_of_afs), 0) END AS orders_first_30_days_of_afs,
    MAX(ss.StartAt) AS sales_start_date,
    MAX(psb.supplier_code) AS supplier_code,
    MAX(psb.buyer) AS buyer,
    MAX(inv.Inventory) AS current_inventory
FROM products p
LEFT JOIN variants v
    ON v.ProductID = p.ID
LEFT JOIN temp_inventory inv
    ON inv.ProductID = p.ID
LEFT JOIN temp_all_time_orders ato
    ON ato.ProductID = p.ID
LEFT JOIN sales_start ss
    ON ss.ProductID = p.ID
LEFT JOIN temp_orders_first_30_days o30
    ON o30.ProductID = p.ID
LEFT JOIN temp_price_supplier_buyer psb
    ON psb.ProductID = p.ID
LEFT JOIN analytics_images ai
    ON ai.ProductFID = p.FID
LEFT JOIN app_images api
    ON api.ProductID = p.ID
WHERE p.CategoryID NOT IN (2, 3, 4, 7, 8, 9, 10, 5)
  AND p.FakeDelete = 0
  AND v.FakeDelete = 0
GROUP BY p.ID
HAVING NOT (MAX(p.Name) REGEXP '(^|[^ء-ي])(باله|بالة)([^ء-ي]|$)'   -- 'بالة' / 'باله' as its own word only
            OR MAX(p.SKU) REGEXP 'TER[A-D]')                          -- bale grade code in the SKU (TERA..TERD)
   AND COALESCE(MAX(psb.wholesale_price), 0) != 1
ORDER BY current_inventory DESC
