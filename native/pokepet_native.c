/*
 * pokepet_native.c — Lightweight native C prototype using GTK3 + gtk-layer-shell + Cairo (#96).
 * Benchmarks pure C RAM/CPU footprint against the full Python Pokepet engine without replacing it.
 *
 * Build:  make
 * Run:    ./pokepet-native [sprite_png_path] [frame_w] [frame_h] [scale] [duration_sec]
 */

#include <gtk/gtk.h>
#include <gtk-layer-shell/gtk-layer-shell.h>
#include <cairo.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>

typedef struct {
    GtkWidget *window;
    GtkWidget *area;
    cairo_surface_t *sheet;
    int fw;
    int fh;
    int cols;
    int rows;
    int frame;
    double scale;
    double x;
    double vx;
    int win_w;
    int win_h;
    int last_x;
    int last_w;
    double elapsed_s;
    double max_duration_s;
} NativeApp;

static void apply_click_through(GtkWidget *widget) {
    cairo_region_t *empty = cairo_region_create();
    gtk_widget_input_shape_combine_region(widget, empty);
    GdkWindow *gwin = gtk_widget_get_window(widget);
    if (gwin) {
        gdk_window_input_shape_combine_region(gwin, empty, 0, 0);
    }
    cairo_region_destroy(empty);
}

static void on_realize(GtkWidget *w, gpointer data) {
    (void)data;
    apply_click_through(w);
}

static void on_size_alloc(GtkWidget *w, GtkAllocation *alloc, gpointer data) {
    NativeApp *app = (NativeApp *)data;
    if (alloc->width > 1 && alloc->height > 1) {
        app->win_w = alloc->width;
        app->win_h = alloc->height;
    }
    apply_click_through(w);
}

static gboolean on_draw(GtkWidget *widget, cairo_t *cr, gpointer data) {
    (void)widget;
    NativeApp *app = (NativeApp *)data;

    cairo_save(cr);
    cairo_set_operator(cr, CAIRO_OPERATOR_SOURCE);
    cairo_set_source_rgba(cr, 0.0, 0.0, 0.0, 0.0);
    cairo_paint(cr);
    cairo_restore(cr);

    cairo_set_operator(cr, CAIRO_OPERATOR_OVER);

    double sw = app->fw * app->scale;
    double sh = app->fh * app->scale;
    double draw_x = floor(app->x - sw * 0.5);
    double draw_y = floor(app->win_h - sh);

    if (app->sheet) {
        int row = (app->rows >= 8) ? (app->vx >= 0 ? 2 : 6) : 0;
        int col = app->frame % (app->cols > 0 ? app->cols : 1);
        cairo_save(cr);
        cairo_translate(cr, draw_x, draw_y);
        cairo_scale(cr, app->scale, app->scale);
        cairo_rectangle(cr, 0, 0, app->fw, app->fh);
        cairo_clip(cr);
        cairo_set_source_surface(cr, app->sheet, -col * app->fw, -row * app->fh);
        cairo_pattern_set_filter(cairo_get_source(cr), CAIRO_FILTER_NEAREST);
        cairo_paint(cr);
        cairo_restore(cr);
    } else {
        /* Fallback crisp pixel-art Poké Ball sprite if no PNG passed */
        double r = 14.0 * app->scale;
        double cx = app->x;
        double cy = app->win_h - r - 2.0;
        cairo_set_source_rgba(cr, 0.92, 0.18, 0.20, 0.96);
        cairo_arc(cr, cx, cy, r, M_PI, 2.0 * M_PI);
        cairo_fill(cr);
        cairo_set_source_rgba(cr, 0.98, 0.98, 0.98, 0.96);
        cairo_arc(cr, cx, cy, r, 0.0, M_PI);
        cairo_fill(cr);
        cairo_set_source_rgba(cr, 0.12, 0.12, 0.15, 0.96);
        cairo_rectangle(cr, cx - r, cy - 2.0, r * 2.0, 4.0);
        cairo_fill(cr);
    }
    return FALSE;
}

static gboolean on_tick(gpointer data) {
    NativeApp *app = (NativeApp *)data;
    const double dt = 0.02;
    app->elapsed_s += dt;
    if (app->max_duration_s > 0.0 && app->elapsed_s >= app->max_duration_s) {
        gtk_main_quit();
        return G_SOURCE_REMOVE;
    }

    int pad = (int)ceil((app->fw * app->scale) * 0.5) + 16;
    int old_x = app->last_x;
    int old_w = app->last_w;

    app->x += app->vx * dt;
    if (app->x < pad) {
        app->x = pad;
        app->vx = fabs(app->vx);
    } else if (app->win_w > pad * 2 && app->x > app->win_w - pad) {
        app->x = app->win_w - pad;
        app->vx = -fabs(app->vx);
    }

    static int anim_acc = 0;
    anim_acc += 20;
    if (anim_acc >= 120) {
        anim_acc = 0;
        app->frame++;
    }

    int nw = (int)ceil(app->fw * app->scale) + 24;
    int nx = (int)floor(app->x - nw * 0.5);
    int ny = app->win_h - (int)ceil(app->fh * app->scale) - 16;
    if (ny < 0) ny = 0;
    int nh = app->win_h - ny;

    if (old_w > 0) {
        gtk_widget_queue_draw_area(app->area, old_x < 0 ? 0 : old_x, ny, old_w, nh);
    }
    gtk_widget_queue_draw_area(app->area, nx < 0 ? 0 : nx, ny, nw, nh);
    app->last_x = nx;
    app->last_w = nw;
    return G_SOURCE_CONTINUE;
}

int main(int argc, char **argv) {
    gtk_init(&argc, &argv);

    NativeApp app = {0};
    app.fw = (argc > 2) ? atoi(argv[2]) : 32;
    app.fh = (argc > 3) ? atoi(argv[3]) : 40;
    app.scale = (argc > 4) ? atof(argv[4]) : 2.0;
    app.max_duration_s = (argc > 5) ? atof(argv[5]) : 0.0;
    if (app.fw <= 0) app.fw = 32;
    if (app.fh <= 0) app.fh = 40;
    if (app.scale < 0.5 || app.scale > 8.0) app.scale = 2.0;

    if (argc > 1 && argv[1][0] != '\0') {
        cairo_surface_t *s = cairo_image_surface_create_from_png(argv[1]);
        if (cairo_surface_status(s) == CAIRO_STATUS_SUCCESS) {
            app.sheet = s;
            app.cols = cairo_image_surface_get_width(s) / app.fw;
            app.rows = cairo_image_surface_get_height(s) / app.fh;
        } else {
            cairo_surface_destroy(s);
        }
    }

    app.win_w = 1920;
    app.win_h = 1080;
    app.x = 240.0;
    app.vx = 95.0;

    app.window = gtk_window_new(GTK_WINDOW_TOPLEVEL);
    gtk_window_set_title(GTK_WINDOW(app.window), "pokepet-native");
    gtk_window_set_decorated(GTK_WINDOW(app.window), FALSE);
    gtk_window_set_accept_focus(GTK_WINDOW(app.window), FALSE);
    gtk_widget_set_app_paintable(app.window, TRUE);

    GdkScreen *screen = gtk_widget_get_screen(app.window);
    GdkVisual *visual = gdk_screen_get_rgba_visual(screen);
    if (visual) {
        gtk_widget_set_visual(app.window, visual);
    }

    gtk_layer_init_for_window(GTK_WINDOW(app.window));
    gtk_layer_set_layer(GTK_WINDOW(app.window), GTK_LAYER_SHELL_LAYER_OVERLAY);
    gtk_layer_set_namespace(GTK_WINDOW(app.window), "pokepet-native");
    gtk_layer_set_anchor(GTK_WINDOW(app.window), GTK_LAYER_SHELL_EDGE_TOP, TRUE);
    gtk_layer_set_anchor(GTK_WINDOW(app.window), GTK_LAYER_SHELL_EDGE_BOTTOM, TRUE);
    gtk_layer_set_anchor(GTK_WINDOW(app.window), GTK_LAYER_SHELL_EDGE_LEFT, TRUE);
    gtk_layer_set_anchor(GTK_WINDOW(app.window), GTK_LAYER_SHELL_EDGE_RIGHT, TRUE);
    gtk_layer_set_exclusive_zone(GTK_WINDOW(app.window), -1);
    gtk_layer_set_keyboard_mode(GTK_WINDOW(app.window), GTK_LAYER_SHELL_KEYBOARD_MODE_NONE);

    app.area = gtk_drawing_area_new();
    gtk_widget_set_app_paintable(app.area, TRUE);
    gtk_container_add(GTK_CONTAINER(app.window), app.area);

    g_signal_connect(app.window, "realize", G_CALLBACK(on_realize), &app);
    g_signal_connect(app.window, "size-allocate", G_CALLBACK(on_size_alloc), &app);
    g_signal_connect(app.area, "draw", G_CALLBACK(on_draw), &app);
    g_signal_connect(app.window, "destroy", G_CALLBACK(gtk_main_quit), NULL);

    gtk_widget_show_all(app.window);
    apply_click_through(app.window);
    apply_click_through(app.area);

    g_timeout_add(20, on_tick, &app);
    gtk_main();

    if (app.sheet) {
        cairo_surface_destroy(app.sheet);
    }
    return 0;
}
