#include "window.h"

#include "cart.h"

static const char *const label_text[] = {
  [KiteLabel_signIn] = "Sign in to check out",
  [KiteLabel_addItems] = "Add an item",
  [KiteLabel_removeSoldOut] = "Remove sold-out items",
  [KiteLabel_overLimit] = "Over the 10-item limit",
  [KiteLabel_addCard] = "Add a card",
  [KiteLabel_updateCard] = "Update your card",
  [KiteLabel_placeOrder] = "Place order",
};

// The order of the choices in each menu, and the tag each one stands for.
static const char *const card_text[] = { "No card", "Valid", "Expired", NULL };
static const int card_tags[] = { NO_CARD, KiteCard_cardValid, KiteCard_cardExpired };
static const char *const stock_text[] = { "In stock", "Backordered", "Sold out", NULL };
static const int stock_tags[] = { KiteStock_inStock, KiteStock_backordered, KiteStock_soldOut };

static void refresh(struct window *self) {
  struct cart cart = {
    .signed_in = gtk_switch_get_active(self->signed_in),
    .card = card_tags[gtk_drop_down_get_selected(self->card)],
    .count = CART_LINES,
  };
  for (int i = 0; i < CART_LINES; i++) {
    cart.lines[i].quantity = gtk_spin_button_get_value_as_int(self->quantity[i]);
    cart.lines[i].stock = stock_tags[gtk_drop_down_get_selected(self->stock[i])];
  }
  struct decision decision = decide(&cart);
  char *total = g_strdup_printf("%lld items, %lld backordered", decision.items, decision.waiting);
  gtk_label_set_text(self->total, total);
  g_free(total);
  gtk_button_set_label(self->button, label_text[decision.label]);
  gtk_widget_set_sensitive(GTK_WIDGET(self->button), !decision.disabled);
}

static GtkWidget *row(GtkBox *parent, const char *title) {
  GtkWidget *box = gtk_box_new(GTK_ORIENTATION_HORIZONTAL, 12);
  GtkWidget *label = gtk_label_new(title);
  gtk_widget_set_hexpand(label, TRUE);
  gtk_widget_set_halign(label, GTK_ALIGN_START);
  gtk_box_append(GTK_BOX(box), label);
  gtk_box_append(parent, box);
  return box;
}

struct window *window_new(void) {
  static const struct { const char *name; int quantity, stock; } items[CART_LINES] = {
    { "Mug", 2, 0 }, { "Poster", 1, 1 }, { "T-shirt", 0, 2 },
  };
  struct window *self = g_new0(struct window, 1);
  self->window = GTK_WINDOW(gtk_window_new());
  gtk_window_set_title(self->window, "Checkout");
  g_object_set_data_full(G_OBJECT(self->window), "checkout", self, g_free);

  GtkWidget *box = gtk_box_new(GTK_ORIENTATION_VERTICAL, 12);
  gtk_widget_set_margin_top(box, 18);
  gtk_widget_set_margin_bottom(box, 18);
  gtk_widget_set_margin_start(box, 18);
  gtk_widget_set_margin_end(box, 18);
  gtk_window_set_child(self->window, box);

  self->signed_in = GTK_SWITCH(gtk_switch_new());
  gtk_switch_set_active(self->signed_in, TRUE);
  gtk_box_append(GTK_BOX(row(GTK_BOX(box), "Signed in")), GTK_WIDGET(self->signed_in));
  self->card = GTK_DROP_DOWN(gtk_drop_down_new_from_strings(card_text));
  gtk_drop_down_set_selected(self->card, 1);
  gtk_box_append(GTK_BOX(row(GTK_BOX(box), "Card")), GTK_WIDGET(self->card));

  for (int i = 0; i < CART_LINES; i++) {
    GtkWidget *line = row(GTK_BOX(box), items[i].name);
    self->quantity[i] = GTK_SPIN_BUTTON(gtk_spin_button_new_with_range(0, 9, 1));
    gtk_spin_button_set_value(self->quantity[i], items[i].quantity);
    self->stock[i] = GTK_DROP_DOWN(gtk_drop_down_new_from_strings(stock_text));
    gtk_drop_down_set_selected(self->stock[i], items[i].stock);
    gtk_box_append(GTK_BOX(line), GTK_WIDGET(self->quantity[i]));
    gtk_box_append(GTK_BOX(line), GTK_WIDGET(self->stock[i]));
    g_signal_connect_swapped(self->quantity[i], "value-changed", G_CALLBACK(refresh), self);
    g_signal_connect_swapped(self->stock[i], "notify::selected", G_CALLBACK(refresh), self);
  }
  self->total = GTK_LABEL(gtk_label_new(NULL));
  self->button = GTK_BUTTON(gtk_button_new());
  gtk_widget_add_css_class(GTK_WIDGET(self->button), "suggested-action");
  gtk_box_append(GTK_BOX(box), GTK_WIDGET(self->total));
  gtk_box_append(GTK_BOX(box), GTK_WIDGET(self->button));

  g_signal_connect_swapped(self->signed_in, "notify::active", G_CALLBACK(refresh), self);
  g_signal_connect_swapped(self->card, "notify::selected", G_CALLBACK(refresh), self);
  refresh(self);
  return self;
}
