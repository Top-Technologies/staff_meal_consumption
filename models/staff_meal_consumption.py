from odoo import api, fields, models, _
from odoo.exceptions import UserError


class StaffMealConsumption(models.Model):
    _name = "staff.meal.consumption"
    _description = "Staff Meal Bulk Consumption Request"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "date desc, id desc"

    def _default_location_id(self):
        warehouse = self.env["stock.warehouse"].search(
            [("company_id", "=", self.env.company.id)], limit=1
        )
        return warehouse.lot_stock_id if warehouse else False

    def _default_dest_location_id(self):
        return self.env.ref(
            "staff_meal_consumption.stock_location_staff_meal", raise_if_not_found=False
        )

    def _default_journal_id(self):
        return self.env["account.journal"].search(
            [("type", "=", "general"), ("company_id", "=", self.env.company.id)],
            limit=1,
        )

    def _default_analytic_account_id(self):
        return self.env.ref(
            "staff_meal_consumption.analytic_account_staff_meal_general",
            raise_if_not_found=False,
        )

    name = fields.Char(
        string="Reference",
        default="New",
        copy=False,
        readonly=True,
        tracking=True,
    )
    description = fields.Char(string="Description")
    date = fields.Datetime(
        string="Inventory Date",
        default=fields.Datetime.now,
        required=True,
        tracking=True,
    )
    location_id = fields.Many2one(
        comodel_name="stock.location",
        string="Source Location",
        required=True,
        default=_default_location_id,
        domain="[('usage', '=', 'internal'), '|', ('company_id', '=', False), ('company_id', '=', company_id)]",
        tracking=True,
    )
    dest_location_id = fields.Many2one(
        comodel_name="stock.location",
        string="Consumption Location",
        required=True,
        default=_default_dest_location_id,
        domain="[('usage', 'in', ('inventory', 'production')), '|', ('company_id', '=', False), ('company_id', '=', company_id)]",
        tracking=True,
    )
    initiator_id = fields.Many2one(
        comodel_name="res.users",
        string="Request Initiator",
        default=lambda self: self.env.user,
        readonly=True,
        tracking=True,
    )
    approver_id = fields.Many2one(
        comodel_name="res.users",
        string="Approver",
        readonly=True,
        copy=False,
        tracking=True,
    )
    responsible_id = fields.Many2one(
        comodel_name="hr.employee",
        string="Responsible Staff",
        tracking=True,
    )
    department_id = fields.Many2one(
        comodel_name="hr.department",
        string="Department",
        tracking=True,
    )
    operation_type = fields.Char(
        string="Operation Type",
        default="Direct Expense",
        readonly=True,
    )
    adjustment_account_id = fields.Many2one(
        comodel_name="account.account",
        string="Adjustment / Expense Account",
        required=True,
        domain="[('deprecated', '=', False), ('company_ids', 'in', [company_id])]",
        tracking=True,
    )
    credit_account_id = fields.Many2one(
        comodel_name="account.account",
        string="Credit / Inventory Account",
        help="Used when products use Manual inventory valuation (no automated valuation entry created by stock moves).",
        domain="[('deprecated', '=', False), ('company_ids', 'in', [company_id])]",
    )
    journal_id = fields.Many2one(
        comodel_name="account.journal",
        string="Journal",
        required=True,
        default=_default_journal_id,
        domain="[('type', '=', 'general'), ('company_id', '=', company_id)]",
    )
    analytic_account_id = fields.Many2one(
        comodel_name="account.analytic.account",
        string="Analytic Account",
        required=True,
        default=_default_analytic_account_id,
        domain="['|', ('company_id', '=', False), ('company_id', '=', company_id)]",
        tracking=True,
    )
    staff_count = fields.Integer(
        string="Staff / Portion Count",
        default=1,
        required=True,
        tracking=True,
        help="Number of employees served from this batch, used to compute Cost per Staff.",
    )
    line_ids = fields.One2many(
        comodel_name="staff.meal.consumption.line",
        inverse_name="request_id",
        string="Raw Materials",
        copy=True,
    )
    stock_move_ids = fields.Many2many(
        comodel_name="stock.move",
        relation="staff_meal_stock_move_rel",
        column1="request_id",
        column2="move_id",
        string="Product Moves",
        copy=False,
        readonly=True,
    )
    account_move_ids = fields.Many2many(
        comodel_name="account.move",
        relation="staff_meal_account_move_rel",
        column1="request_id",
        column2="move_id",
        string="Accounting Entries",
        copy=False,
        readonly=True,
    )
    manual_account_move_id = fields.Many2one(
        comodel_name="account.move",
        string="Expense / Reclass Entry",
        copy=False,
        readonly=True,
    )
    stock_move_count = fields.Integer(compute="_compute_counts")
    account_move_count = fields.Integer(compute="_compute_counts")
    total_cost = fields.Monetary(
        string="Total Cost",
        compute="_compute_totals",
        store=True,
        currency_field="currency_id",
    )
    cost_per_staff = fields.Monetary(
        string="Cost per Staff",
        compute="_compute_totals",
        store=True,
        currency_field="currency_id",
    )
    company_id = fields.Many2one(
        comodel_name="res.company",
        string="Company",
        required=True,
        default=lambda self: self.env.company,
    )
    currency_id = fields.Many2one(related="company_id.currency_id", readonly=True)
    state = fields.Selection(
        selection=[
            ("draft", "Draft"),
            ("to_approve", "Awaiting Approval"),
            ("approved", "Approved"),
            ("validated", "Validated"),
            ("cancel", "Cancelled"),
        ],
        default="draft",
        copy=False,
        tracking=True,
    )

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("name", "New") == "New":
                vals["name"] = (
                    self.env["ir.sequence"].next_by_code("staff.meal.consumption") or "New"
                )
        return super().create(vals_list)

    @api.depends("stock_move_ids", "account_move_ids")
    def _compute_counts(self):
        for rec in self:
            rec.stock_move_count = len(rec.stock_move_ids)
            rec.account_move_count = len(rec.account_move_ids)

    @api.depends("line_ids.total_cost", "staff_count")
    def _compute_totals(self):
        for rec in self:
            total = sum(rec.line_ids.mapped("total_cost"))
            rec.total_cost = total
            rec.cost_per_staff = total / rec.staff_count if rec.staff_count > 0 else 0.0

    def action_submit(self):
        for rec in self:
            if rec.state != "draft":
                continue
            if not rec.line_ids:
                raise UserError(_("Add at least one raw material line before submitting."))
            if rec.staff_count <= 0:
                raise UserError(_("Staff / Portion Count must be greater than zero."))
            if any(line.product_qty <= 0 for line in rec.line_ids):
                raise UserError(_("Consumption quantity must be greater than zero for all lines."))
            rec.state = "to_approve"

    def action_approve(self):
        if not self.env.user.has_group("staff_meal_consumption.group_staff_meal_manager"):
            raise UserError(_("Only Staff Meal Managers can approve requests."))
        for rec in self:
            if rec.state != "to_approve":
                continue
            rec.write({
                "approver_id": self.env.user.id,
                "state": "approved",
            })

    def action_validate(self):
        if not self.env.user.has_group("staff_meal_consumption.group_staff_meal_manager"):
            raise UserError(_("Only Staff Meal Managers can validate requests."))
        for rec in self:
            if rec.state != "approved":
                raise UserError(_("Only approved requests can be validated."))
            if not rec.line_ids:
                raise UserError(_("Add at least one raw material line before validating."))
            if rec.staff_count <= 0:
                raise UserError(_("Staff / Portion Count must be greater than zero."))
            if any(line.product_qty <= 0 for line in rec.line_ids):
                raise UserError(_("Consumption quantity must be greater than zero for all lines."))

            rec_sudo = rec.sudo()
            created_moves = self.env["stock.move"].sudo()
            auto_entries = self.env["account.move"].sudo()

            for line in rec_sudo.line_ids:
                # Optional strict stock check: uncomment to block negative stock
                # if line.product_qty > line.available_qty:
                #     raise UserError(_("Insufficient stock for %s.") % line.product_id.display_name)

                move = self.env["stock.move"].sudo().create({
                    "name": f"{rec.name} - {line.product_id.display_name}",
                    "product_id": line.product_id.id,
                    "product_uom_qty": line.product_qty,
                    "product_uom": line.product_uom_id.id,
                    "location_id": rec.location_id.id,
                    "location_dest_id": rec.dest_location_id.id,
                    "company_id": rec.company_id.id,
                    "origin": rec.name,
                    "date": rec.date,
                })
                move._action_confirm()
                move._action_assign()
                move.quantity = line.product_qty
                move.picked = True
                move._action_done()
                line.move_id = move.id
                created_moves |= move

                if "account_move_ids" in move._fields:
                    auto_entries |= move.account_move_ids
                if move.stock_valuation_layer_ids:
                    auto_entries |= move.stock_valuation_layer_ids.mapped(
                        "account_move_id"
                    ).filtered(bool)

            rec_sudo.stock_move_ids = [(4, m.id) for m in created_moves]
            if auto_entries:
                rec_sudo.account_move_ids = [(4, am.id) for am in auto_entries]

            manual_je = rec_sudo._create_expense_journal_entry()
            if manual_je:
                rec_sudo.manual_account_move_id = manual_je.id
                rec_sudo.account_move_ids = [(4, manual_je.id)]

            rec_sudo.state = "validated"

    def _create_expense_journal_entry(self):
        self.ensure_one()
        currency = self.company_id.currency_id
        accounting_date = fields.Date.context_today(self, self.date)
        analytic_dist = (
            {str(self.analytic_account_id.id): 100.0}
            if self.analytic_account_id
            else False
        )
        aml_vals = []

        for line in self.line_ids:
            amount = currency.round(line.total_cost)
            if currency.is_zero(amount):
                continue

            svl_moves = (
                line.move_id.stock_valuation_layer_ids.mapped("account_move_id").filtered(bool)
                if line.move_id
                else self.env["account.move"]
            )
            if svl_moves:
                # Reclassify from automated valuation debit account to target expense + analytic
                debit_line = svl_moves.line_ids.filtered(lambda l: l.debit > 0)[:1]
                credit_acc = debit_line.account_id
                if not credit_acc:
                    continue
                if credit_acc == self.adjustment_account_id and not analytic_dist:
                    continue
            else:
                # Manual periodic valuation
                credit_acc = (
                    self.credit_account_id
                    or line.product_id.categ_id.property_stock_valuation_account_id
                    or self.dest_location_id.valuation_in_account_id
                )
                if not credit_acc:
                    raise UserError(
                        _(
                            "Please set a 'Credit / Inventory Account' on the request (or configure "
                            "the Stock Valuation account on product category for '%s')."
                        )
                        % line.product_id.display_name
                    )

            debit_vals = {
                "name": f"{self.name} - {line.product_id.display_name} ({self.staff_count} staff)",
                "account_id": self.adjustment_account_id.id,
                "product_id": line.product_id.id,
                "quantity": line.product_qty,
                "debit": amount,
                "credit": 0.0,
            }
            if analytic_dist:
                debit_vals["analytic_distribution"] = analytic_dist

            credit_vals = {
                "name": f"{self.name} - {line.product_id.display_name}",
                "account_id": credit_acc.id,
                "product_id": line.product_id.id,
                "quantity": line.product_qty,
                "debit": 0.0,
                "credit": amount,
            }
            aml_vals.extend([(0, 0, debit_vals), (0, 0, credit_vals)])

        if not aml_vals:
            return self.env["account.move"]

        je = self.env["account.move"].sudo().create({
            "move_type": "entry",
            "journal_id": self.journal_id.id,
            "date": accounting_date,
            "ref": self.name,
            "company_id": self.company_id.id,
            "line_ids": aml_vals,
        })
        je.action_post()
        return je

    def action_cancel(self):
        for rec in self:
            if rec.state == "validated":
                if not self.env.user.has_group("staff_meal_consumption.group_staff_meal_manager"):
                    raise UserError(_("Only Staff Meal Managers can cancel validated requests."))
                rec_sudo = rec.sudo()
                # Return consumed raw materials back to source location
                for move in rec_sudo.stock_move_ids.filtered(
                    lambda m: m.state == "done" and m.location_dest_id == rec.dest_location_id
                ):
                    rev_move = self.env["stock.move"].sudo().create({
                        "name": f"Cancel {rec.name} - {move.product_id.display_name}",
                        "product_id": move.product_id.id,
                        "product_uom_qty": move.product_uom_qty,
                        "product_uom": move.product_uom.id,
                        "location_id": move.location_dest_id.id,
                        "location_dest_id": move.location_id.id,
                        "company_id": rec.company_id.id,
                        "origin": f"Cancel {rec.name}",
                    })
                    rev_move._action_confirm()
                    rev_move._action_assign()
                    rev_move.quantity = move.product_uom_qty
                    rev_move.picked = True
                    rev_move._action_done()
                    rec_sudo.stock_move_ids = [(4, rev_move.id)]
                    if "account_move_ids" in rev_move._fields and rev_move.account_move_ids:
                        rec_sudo.account_move_ids = [
                            (4, am.id) for am in rev_move.account_move_ids
                        ]
                    if rev_move.stock_valuation_layer_ids:
                        svl_jes = rev_move.stock_valuation_layer_ids.mapped(
                            "account_move_id"
                        ).filtered(bool)
                        if svl_jes:
                            rec_sudo.account_move_ids = [(4, am.id) for am in svl_jes]

                # Reverse the manual / reclassification journal entry
                je = rec_sudo.manual_account_move_id
                if je:
                    if je.state == "posted":
                        rev_jes = je._reverse_moves(
                            default_values_list=[{
                                "date": fields.Date.context_today(rec),
                                "ref": f"Reversal of {rec.name}",
                            }],
                            cancel=True,
                        )
                        rec_sudo.account_move_ids = [(4, am.id) for am in rev_jes]
                    elif je.state == "draft":
                        je.button_cancel()

                rec_sudo.state = "cancel"
            else:
                rec.state = "cancel"

    def action_reset_draft(self):
        for rec in self:
            if rec.stock_move_ids or rec.account_move_ids:
                raise UserError(
                    _(
                        "Cannot reset a request that already generated stock or accounting moves. "
                        "Duplicate it to create a new request."
                    )
                )
            rec.state = "draft"

    def action_view_stock_moves(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Product Moves"),
            "res_model": "stock.move",
            "view_mode": "list,form",
            "domain": [("id", "in", self.stock_move_ids.ids)],
            "context": {"create": False},
        }

    def action_view_account_moves(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Accounting Entries"),
            "res_model": "account.move",
            "view_mode": "list,form",
            "domain": [("id", "in", self.account_move_ids.ids)],
            "context": {"create": False},
        }


class StaffMealConsumptionLine(models.Model):
    _name = "staff.meal.consumption.line"
    _description = "Staff Meal Consumption Line"

    request_id = fields.Many2one(
        comodel_name="staff.meal.consumption",
        string="Consumption Request",
        required=True,
        ondelete="cascade",
    )
    product_id = fields.Many2one(
        comodel_name="product.product",
        string="Raw Material / Product",
        required=True,
        domain="[('type', '!=', 'service')]",
    )
    product_uom_category_id = fields.Many2one(
        related="product_id.uom_id.category_id",
        readonly=True,
    )
    product_uom_id = fields.Many2one(
        comodel_name="uom.uom",
        string="Unit of Measure",
        required=True,
        domain="[('category_id', '=', product_uom_category_id)]",
    )
    product_qty = fields.Float(
        string="Consumption Qty",
        digits="Product Unit of Measure",
        default=1.0,
        required=True,
    )
    available_qty = fields.Float(
        string="On Hand",
        compute="_compute_available_qty",
        digits="Product Unit of Measure",
    )
    move_id = fields.Many2one(
        comodel_name="stock.move",
        string="Stock Move",
        copy=False,
        readonly=True,
    )
    currency_id = fields.Many2one(related="request_id.currency_id", readonly=True)
    unit_cost = fields.Monetary(
        string="Unit Cost",
        compute="_compute_costs",
        store=True,
        currency_field="currency_id",
    )
    total_cost = fields.Monetary(
        string="Total Cost",
        compute="_compute_costs",
        store=True,
        currency_field="currency_id",
    )

    @api.onchange("product_id")
    def _onchange_product_id(self):
        if self.product_id:
            self.product_uom_id = self.product_id.uom_id

    @api.depends("product_id", "product_uom_id", "request_id.location_id")
    def _compute_available_qty(self):
        Quant = self.env["stock.quant"]
        for line in self:
            if line.product_id and line.request_id.location_id:
                qty = Quant._get_available_quantity(
                    line.product_id, line.request_id.location_id
                )
                if line.product_uom_id and line.product_uom_id != line.product_id.uom_id:
                    qty = line.product_id.uom_id._compute_quantity(qty, line.product_uom_id)
                line.available_qty = qty
            else:
                line.available_qty = 0.0

    @api.depends(
        "product_id",
        "product_uom_id",
        "product_qty",
        "move_id",
        "move_id.stock_valuation_layer_ids.value",
    )
    def _compute_costs(self):
        for line in self:
            if not line.product_id:
                line.unit_cost = 0.0
                line.total_cost = 0.0
                continue

            if line.move_id and line.move_id.stock_valuation_layer_ids:
                total = abs(sum(line.move_id.stock_valuation_layer_ids.mapped("value")))
                line.total_cost = total
                line.unit_cost = total / line.product_qty if line.product_qty else 0.0
            else:
                price = line.product_id.standard_price
                if line.product_uom_id and line.product_uom_id != line.product_id.uom_id:
                    price = line.product_id.uom_id._compute_price(
                        price, line.product_uom_id
                    )
                line.unit_cost = price
                line.total_cost = price * line.product_qty
