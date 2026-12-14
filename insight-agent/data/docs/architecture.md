# Platform architecture overview
Customers reach us through four entry services: checkout, search, notifications and the public-api.
Checkout calls payments to authorise cards. Payments writes every transaction to ledger-db and asks fraud-score for a risk score.
Search reads from catalog-index. The public-api exposes both payments and search to partner integrations.
Notifications sends order emails through an external email-vendor.
