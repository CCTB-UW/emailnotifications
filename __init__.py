from flask import Blueprint, get_template_attribute, render_template, request
from sqlalchemy.exc import IntegrityError

from CTFd.cache import cache
from CTFd.models import Users, db
from CTFd.plugins.emailnotifications.forms import forms
from CTFd.plugins.emailnotifications.utils import (
    UserNotifs,
    get_user_check,
    send_mail_all_users,
)
from CTFd.plugins.LuaUtils import (
    ConfigPanel,
    _LuaAsset,
    extend_page,
    insert,
    run_after_route,
    run_before_route,
    table_column,
    toggle_config,
)
from CTFd.utils import get_config, set_config
from CTFd.utils.decorators import admins_only, authed_only, ratelimit
from CTFd.utils.decorators.visibility import check_registration_visibility
from CTFd.utils.user import get_current_user, is_admin

cache.memoize()



emailNotifs = Blueprint(
    "emailnotifications",
    __name__,
    template_folder="templates",
    static_folder="staticAssets",
)


def snippet(name):
    return get_template_attribute("snippets/emailNotifFields.html", name)


def load(app):
    app.db.create_all()
    # intitalize jinja globals
    app.jinja_env.globals.update(EmailNotifAssets=_LuaAsset("emailnotifications"))
    app.jinja_env.globals.update(NotificationForms=forms)
    app.jinja_env.globals.update(NotificationsGetCheck=get_user_check)
    app.register_blueprint(emailNotifs, url_prefix="/emailnotifications")

    keys = ["sendEmailNotif", "allowUserCheckmarkNotif"]
    for k in keys:
        if get_config(k) is None:
            toggle_config(k)

    # put every existing user in table
    users = db.session.query(Users).all()
    checks = []
    for u in users:
        checks.append(UserNotifs(u, True))
    for c in checks:
        try:
            db.session.add(c)
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            checks = []

    @app.route("/admin/NotificationForwarding")
    @admins_only
    def notif_config():
        notif = get_config("sendEmailNotif")
        check = get_config("allowUserCheckmarkNotif")
        if notif:
            notif = "enabled"
        else:
            notif = "disabled"

        if check:
            check = "enabled"
        else:
            check = "disabled"

        configs = []
        configs.append(
            ConfigPanel(
                "Email Notifications",
                "Enabling Email-Notifications sends all Notifications to all users per email.\n Disabling also removes the checkmark option from User profiles.",
                notif,
                "sendEmailNotif",
            )
        )
        configs.append(
            ConfigPanel(
                "Opt out",
                "Toggles wether Users can opt out of email Notifications or not.",
                check,
                "allowUserCheckmarkNotif",
            )
        )

        return render_template("notificationConfig.html", configs=configs)

    # These hooks run on every request to their route, so they must not use
    # @admins_only (that would block the route for regular users); they just
    # skip their own work for non-admins instead.
    def notification_post(response):
        if not is_admin():
            return None
        if request.method == "POST" and response[0].get_json():
            email = get_config("sendEmailNotif")
            if email:
                send_mail_all_users(response[0].get_json()["data"])
            elif email is None:
                set_config("sendEmailNotif", "false")

    run_after_route(app, "api.notifications_notificantion_list", notification_post)

    # put every new user in table
    @check_registration_visibility
    @ratelimit(method="POST", limit=10, interval=5)
    def notif_register(res):
        # add user checkmark for email notifications
        if get_current_user():
            check = UserNotifs(get_current_user(), False)
            db.session.add(check)
            db.session.commit()
            db.session.flush()

    run_after_route(app, "auth.register", notif_register)

    def notif_settings_field(_element):
        if not (get_config("allowUserCheckmarkNotif") and get_config("sendEmailNotif")):
            return None
        user = get_current_user()
        if user is None:
            return None
        return snippet("settings_field")(get_user_check(user.id))

    # notifications select under the country field of the user's settings
    extend_page(
        app,
        "views.settings",
        [
            insert(
                "after",
                'form[x-data="SettingsForm"] .mb-3:has(> select[name="country"])',
                notif_settings_field,
            )
        ],
    )

    @authed_only
    def set_notif_check():
        if get_config("sendEmailNotif") and request.method == "PATCH":
            user = get_current_user()
            data = request.get_json(silent=True) or {}
            # Only update the setting when the request actually contains it
            if "notifications" not in data:
                return None
            # email notifications update
            checked = True if data["notifications"] == "true" else False
            db.session.query(UserNotifs).filter(UserNotifs.user == user.id).update(
                {"data": checked}
            )
            db.session.commit()

    run_before_route(app, "api.users_user_private", set_notif_check)

    def patch_user(user_id):
        if not is_admin():
            return None
        if get_config("sendEmailNotif") and request.method == "PATCH":
            data = request.get_json(silent=True) or {}
            # Only update the setting when the request actually contains it
            if "notifications" not in data:
                return None
            checked = True if data["notifications"] == "true" else False
            UserNotifs.query.filter_by(user=user_id).update({"data": checked})
            db.session.commit()

    run_before_route(app, "api.users_user_public", patch_user)

    def delete_user(user_id):
        if not is_admin():
            return None
        if request.method == "DELETE":
            UserNotifs.query.filter_by(user=user_id).delete()

    run_before_route(app, "api.users_user_public", delete_user)

    def admin_user_operations(user_id):
        if not (get_config("sendEmailNotif") and get_config("allowUserCheckmarkNotif")):
            return []
        user = Users.query.filter_by(id=user_id).first()
        if user is None:
            return []
        # notifications select under the country field of the "edit user" modal
        return [
            insert(
                "after",
                '#user-info-edit-form .form-group:has(> select[name="country"])',
                snippet("admin_edit_field")(user),
            )
        ]

    extend_page(app, "admin.users_detail", admin_user_operations)

    def notif_column(soup):
        boxes = soup.select("#teamsboard tbody input[data-user-id]")
        user_ids = [int(box["data-user-id"]) for box in boxes]
        enabled = {
            uid
            for (uid,) in db.session.query(UserNotifs.user).filter(
                UserNotifs.user.in_(user_ids), UserNotifs.data.is_(True)
            )
        }

        def cell(row):
            box = row.select_one("input[data-user-id]")
            check = "true" if box and int(box["data-user-id"]) in enabled else "false"
            return snippet("list_cell")(check)

        table_column("#teamsboard", snippet("list_header")(), cell)(soup)

    extend_page(
        app,
        "admin.users_listing",
        [
            notif_column,
            # our users.js: core bulk edit plus the notifications field. Only the
            # page entry is replaced; the admin main chunk is its own <script>
            insert(
                "replace",
                'script[src*="pages/users-"]',
                lambda _el: _LuaAsset("emailnotifications").js("assets/js/users.js"),
            ),
        ],
    )
