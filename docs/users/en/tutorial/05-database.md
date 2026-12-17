# Lesson 5: tracking with a database

Activities, bookings, costs: in this lesson, you track them in a database and look at them in several ways.

## Create the database

1. In the tree, open the menu of the folder “Travel” and choose **Add a database**. Name it “Activities”.
2. Click **New row** and type “Tram 28”; add two other rows: “Oceanarium” and “Fado evening”.

Each row is a page: **Open** next to a row opens it, to write notes in it.

## Add columns

1. Click **Add a column** at the end of the header. Choose the existing property “Status”.
2. Add a column “Day” of type **Date**, and a column “Cost” of type **Number**. In the menu of “Cost”, choose the format **Euro (€)**.
3. Fill in the cells of each row.

![The database “Activities” as a table](../images/database-table.png)

## Look at it in other ways

1. Click **Add a view** (“+” next to the tabs) and choose **Kanban**. Rows are grouped by “Status”: drag a card to another lane to change its status.
2. Add a **Calendar** view: rows are placed on their day. Drag one to another day to change its date.
3. Back on the table, use **Filter** › **Add a filter** to show only what costs more than 10, and **Sort** to order rows by day.

![The same database as a kanban](../images/database-kanban.png)

## Show it in a page

On “Trip to Lisbon”, type `/linked-database` and choose “Activities”: the database is shown in the page, with its views.

## Going further

- [Databases](../databases.md): columns, views, row templates, moving pages in and out, CSV export.

Next lesson: [Finding again](06-find.md).
