{
    "name": "Staff Meal Bulk Consumption",
    "version": "18.0.1.0.0",
    "category": "Inventory/Inventory",
    "summary": "Direct raw-material consumption for mass-produced staff meals with pooled analytic costing and headcount tracking",
    "depends": ["stock", "stock_account", "account", "hr", "analytic", "mail"],
    "data": [
        "security/staff_meal_security.xml",
        "security/ir.model.access.csv",
        "data/staff_meal_data.xml",
        "views/staff_meal_consumption_views.xml",
    ],
    "installable": True,
    "application": False,
    "license": "LGPL-3",
}
