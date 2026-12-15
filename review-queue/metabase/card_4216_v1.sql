-- Metabase question #4216 as it was before 15 Dec 2026 (kept for rollback). Database 2 (MySQL).
WITH temp_inventory AS (
    SELECT
        v.ProductID,
        SUM(v.Inventory) AS Inventory
    FROM variants v
    WHERE v.FakeDelete = 0
    GROUP BY v.ProductID
),

temp_all_time_orders AS (
    SELECT
        p.ID AS ProductID,
        COUNT(DISTINCT o.ID) AS TotalOrdersCount
    FROM products p
    LEFT JOIN variants v
        ON v.ProductID = p.ID
    LEFT JOIN order_items oi
        ON oi.VariantID = v.ID
    LEFT JOIN orders o
        ON o.ID = oi.OrderID
    LEFT JOIN vw_orders_is_net won
        ON won.OrderID = o.ID
    WHERE o.FakeDelete = 0
      AND won.isGross = 1
      AND o.type = 'order'
    GROUP BY p.ID
),

temp_orders_first_30_days AS (
    SELECT
        p.ID AS ProductID,
        COUNT(DISTINCT o.ID) AS orders_first_30_days_of_afs
    FROM products p
    LEFT JOIN variants v
        ON v.ProductID = p.ID
    LEFT JOIN order_items oi
        ON oi.VariantID = v.ID
    LEFT JOIN orders o
        ON o.ID = oi.OrderID
    LEFT JOIN vw_orders_is_net won
        ON won.OrderID = o.ID
    LEFT JOIN analytics.afs_report afs
        ON afs.FID = p.FID
    WHERE o.FakeDelete = 0
      AND won.isGross = 1
      AND o.type = 'order'
      AND afs.AFS IS NOT NULL
      AND o.CreatedAt >= afs.AFS
      AND o.CreatedAt < DATE_ADD(afs.AFS, INTERVAL 30 DAY)
    GROUP BY p.ID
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

product_images AS (
    SELECT
        products_fid AS ProductFID,
        image_url
    FROM (
        SELECT
            pi.products_fid,
            pi.image_url,
            ROW_NUMBER() OVER (
                PARTITION BY pi.products_fid
                ORDER BY pi.id ASC
            ) AS rn
        FROM analytics.product_image pi
        WHERE pi.image_url IS NOT NULL
          AND pi.image_url != ''
          AND pi.image_url NOT LIKE '%.mp4%'
    ) x
    WHERE x.rn = 1
)

SELECT
    p.FID AS product_fid,
    MAX(p.Name) AS product_name,
    p.SKU,
    MAX(p.CreatedAt) AS product_creation_date,
    MAX(img.image_url) AS main_image_link,
    MAX(psb.sourcing_price) AS sourcing_price,
    MAX(psb.wholesale_price) AS wholesale_price,
    MAX(psb.minimum_price) AS minimum_price,
    COALESCE(MAX(ato.TotalOrdersCount), 0) AS lifetime_orders,
    COALESCE(MAX(o30.orders_first_30_days_of_afs), 0) AS orders_first_30_days_of_afs,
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
LEFT JOIN temp_orders_first_30_days o30
    ON o30.ProductID = p.ID
LEFT JOIN temp_price_supplier_buyer psb
    ON psb.ProductID = p.ID
LEFT JOIN product_images img
    ON img.ProductFID = p.FID
WHERE p.CategoryID NOT IN (1, 2, 3, 4, 7, 8, 9, 10, 5)
  AND p.FakeDelete = 0
  AND v.FakeDelete = 0
GROUP BY p.ID
HAVING MAX(img.image_url) IS NOT NULL
   AND MAX(p.Name) NOT LIKE '%باله%'
   AND MAX(p.Name) NOT LIKE '%بالة%'
   AND MAX(psb.wholesale_price) != 1
   AND MAX(psb.sourcing_price) IS NOT NULL
   
ORDER BY current_inventory DESC;
