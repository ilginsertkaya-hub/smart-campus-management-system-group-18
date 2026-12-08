drop table if exists shuttle_booking cascade;
drop table if exists shuttle_trip cascade;
drop table if exists parking_spot_reservation cascade;
drop table if exists facility_reservation cascade;
drop table if exists service_call cascade;
drop table if exists room_facility cascade;
drop table if exists staff cascade;
drop table if exists campus_user cascade;
drop table if exists building cascade;

create table building (
   building_id serial primary key,
   building_name varchar(100) not null unique,
   building_type varchar(30) not null,
   campus_zone varchar(10) not null,
   constraint chk_building_type check (building_type in ('Faculty', 'Library', 'Sports_Complex', 'Transportation_Hub')),
   constraint chk_campus_zone check (campus_zone in ('North', 'South', 'Central'))
);

create table campus_user (
   user_id serial primary key,
   username varchar(30) not null unique,
   password_hash varchar(255) not null,
   app_role varchar(10) not null default 'user',
   first_name varchar(50) not null,
   last_name varchar(50) not null,
   email varchar(100) not null unique,
   department varchar(100) not null,
   user_type varchar(20) not null default 'Student',
   constraint chk_user_email check (email like '%_@_%'),
   constraint chk_user_type check (user_type in ('Student', 'Faculty', 'Staff_Member')),
   constraint chk_app_role check (app_role in ('admin', 'user'))
);

create table staff (
   staff_id serial primary key,
   building_id int not null,
   first_name varchar(50) not null,
   last_name varchar(50) not null,
   role varchar(20) not null,
   phone_number varchar(20) not null,
   shift varchar(10) not null,
   constraint fk_staff_building foreign key (building_id) references building(building_id) on delete restrict,
   constraint chk_staff_role check (role in ('Cleaning', 'Maintenance', 'Driver')),
   constraint chk_staff_shift check (shift in ('Morning', 'Evening', 'Night'))
);

create table room_facility (
   facility_id serial primary key,
   building_id int not null,
   facility_name_or_code varchar(100) not null,
   facility_type varchar(20) not null,
   capacity int not null,
   constraint fk_facility_building foreign key (building_id) references building(building_id) on delete restrict,
   constraint uq_facility_name_in_building unique (building_id, facility_name_or_code),
   constraint chk_facility_type check (facility_type in ('Classroom', 'Restroom', 'Study_Room', 'Pool_Lane', 'Gym_Area')),
   constraint chk_facility_capacity check (capacity > 0)
);

create table service_call (
   call_id serial primary key,
   facility_id int not null,
   reported_by_user_id int not null,
   assigned_staff_id int,
   issue_type varchar(20) not null,
   description text not null,
   status varchar(20) not null default 'Pending',
   created_at timestamp not null default current_timestamp,
   resolved_at timestamp,
   constraint fk_call_facility foreign key (facility_id) references room_facility(facility_id) on delete restrict,
   constraint fk_call_reporter foreign key (reported_by_user_id) references campus_user(user_id) on delete restrict,
   constraint fk_call_staff foreign key (assigned_staff_id) references staff(staff_id) on delete restrict,
   constraint chk_call_issue_type check (issue_type in ('Cleaning', 'Plumbing', 'Electrical', 'Hardware')),
   constraint chk_call_status check (status in ('Pending', 'In Progress', 'Resolved')),
   constraint chk_call_assigned check (status = 'Pending' or assigned_staff_id is not null),
   constraint chk_call_resolved check ((status = 'Resolved' and resolved_at is not null) or (status <> 'Resolved' and resolved_at is null)),
   constraint chk_call_times check (resolved_at is null or resolved_at >= created_at)
);

create table facility_reservation (
   reservation_id serial primary key,
   user_id int not null,
   facility_id int not null,
   start_time timestamp not null,
   end_time timestamp not null,
   attendee_count int not null default 1,
   status varchar(20) not null default 'Active',
   constraint fk_res_user foreign key (user_id) references campus_user(user_id) on delete cascade,
   constraint fk_res_facility foreign key (facility_id) references room_facility(facility_id) on delete cascade,
   constraint chk_res_times check (end_time > start_time),
   constraint chk_res_attendees check (attendee_count >= 1),
   constraint chk_res_status check (status in ('Active', 'Completed', 'Cancelled'))
);

create table parking_spot_reservation (
   parking_res_id serial primary key,
   user_id int not null,
   parking_area_name varchar(100) not null,
   spot_number varchar(10) not null,
   license_plate varchar(15) not null,
   reservation_date date not null default current_date,
   status varchar(20) not null default 'Active',
   constraint fk_parking_user foreign key (user_id) references campus_user(user_id) on delete cascade,
   constraint chk_parking_status check (status in ('Active', 'Completed', 'Cancelled'))
);

create table shuttle_trip (
   trip_id serial primary key,
   driver_staff_id int not null,
   route_name varchar(100) not null,
   departure_time timestamp not null,
   capacity int not null,
   constraint fk_trip_driver foreign key (driver_staff_id) references staff(staff_id) on delete restrict,
   constraint uq_trip_route_time unique (route_name, departure_time),
   constraint chk_trip_capacity check (capacity > 0)
);

create table shuttle_booking (
   booking_id serial primary key,
   trip_id int not null,
   user_id int not null,
   queue_number int not null,
   status varchar(20) not null default 'Confirmed',
   constraint fk_booking_trip foreign key (trip_id) references shuttle_trip(trip_id) on delete cascade,
   constraint fk_booking_user foreign key (user_id) references campus_user(user_id) on delete cascade,
   constraint uq_booking_queue unique (trip_id, queue_number),
   constraint uq_booking_user unique (trip_id, user_id),
   constraint chk_booking_queue check (queue_number > 0),
   constraint chk_booking_status check (status in ('Confirmed', 'Boarded', 'Cancelled'))
);

create or replace function fn_check_room_capacity() returns trigger language plpgsql as $$
declare v_capacity int;
begin
   select capacity into v_capacity from room_facility where facility_id = new.facility_id;
   if new.attendee_count > v_capacity then
       raise exception 'Facility % holds at most % people (requested %)', new.facility_id, v_capacity, new.attendee_count;
   end if;
   return new;
end; $$;
create trigger tr_check_room_capacity before insert or update on facility_reservation for each row execute function fn_check_room_capacity();

create or replace function fn_check_reservation_overlap() returns trigger language plpgsql as $$
declare v_overlaps int;
begin
   if new.status = 'Active' then
       select count(*) into v_overlaps from facility_reservation
       where facility_id = new.facility_id and status = 'Active' and reservation_id <> new.reservation_id
         and start_time < new.end_time and end_time > new.start_time;
       if v_overlaps > 0 then
           raise exception 'Facility % is already reserved between % and %', new.facility_id, new.start_time, new.end_time;
       end if;
   end if;
   return new;
end; $$;
create trigger tr_check_reservation_overlap before insert or update on facility_reservation for each row execute function fn_check_reservation_overlap();

create or replace function fn_check_parking_spot() returns trigger language plpgsql as $$
declare v_taken int;
begin
   if new.status = 'Active' then
       select count(*) into v_taken from parking_spot_reservation
       where parking_area_name = new.parking_area_name and spot_number = new.spot_number
         and reservation_date = new.reservation_date and status = 'Active' and parking_res_id <> new.parking_res_id;
       if v_taken > 0 then
           raise exception 'Spot % in % is already reserved on %', new.spot_number, new.parking_area_name, new.reservation_date;
       end if;
   end if;
   return new;
end; $$;
create trigger tr_check_parking_spot before insert or update on parking_spot_reservation for each row execute function fn_check_parking_spot();

create or replace function fn_check_shuttle_capacity() returns trigger language plpgsql as $$
declare v_capacity int; v_booked int;
begin
   if new.status <> 'Cancelled' then
       select capacity into v_capacity from shuttle_trip where trip_id = new.trip_id;
       select count(*) into v_booked from shuttle_booking where trip_id = new.trip_id and status <> 'Cancelled' and booking_id <> new.booking_id;
       if v_booked >= v_capacity then
           raise exception 'Shuttle trip % is full (% seats)', new.trip_id, v_capacity;
       end if;
   end if;
   return new;
end; $$;
create trigger tr_check_shuttle_capacity before insert or update on shuttle_booking for each row execute function fn_check_shuttle_capacity();

create or replace function fn_check_driver_role() returns trigger language plpgsql as $$
declare v_role varchar(20);
begin
   select role into v_role from staff where staff_id = new.driver_staff_id;
   if v_role <> 'Driver' then
       raise exception 'Staff % is a % member, not a driver', new.driver_staff_id, v_role;
   end if;
   return new;
end; $$;
create trigger tr_check_driver_role before insert or update on shuttle_trip for each row execute function fn_check_driver_role();

create or replace function fn_set_resolved_at() returns trigger language plpgsql as $$
begin
   if new.status = 'Resolved' and new.resolved_at is null then new.resolved_at := current_timestamp;
   elsif new.status <> 'Resolved' then new.resolved_at := null;
   end if;
   return new;
end; $$;
create trigger tr_set_resolved_at before insert or update on service_call for each row execute function fn_set_resolved_at();

insert into building (building_name, building_type, campus_zone) values
   ('Faculty of Engineering', 'Faculty', 'North'),
   ('Faculty of Architecture', 'Faculty', 'North'),
   ('Central Library', 'Library', 'Central'),
   ('Sports Complex', 'Sports_Complex', 'South'),
   ('Transportation & Fleet Hub', 'Transportation_Hub', 'South');

insert into campus_user (username, password_hash, app_role, first_name, last_name, email, department, user_type) values
   ('ayse.yilmaz', 'placeholder', 'user', 'Ayse', 'Yilmaz', 'ayse.yilmaz@student.atilim.edu.tr', 'Computer Engineering', 'Student'),
   ('mehmet.kaya', 'placeholder', 'user', 'Mehmet', 'Kaya', 'mehmet.kaya@student.atilim.edu.tr', 'Architecture', 'Student'),
   ('zeynep.demir', 'placeholder', 'user', 'Zeynep', 'Demir', 'zeynep.demir@atilim.edu.tr', 'Computer Engineering', 'Faculty'),
   ('can.ozturk', 'placeholder', 'user', 'Can', 'Ozturk', 'can.ozturk@student.atilim.edu.tr', 'Civil Engineering', 'Student'),
   ('elif.sahin', 'placeholder', 'admin', 'Elif', 'Sahin', 'elif.sahin@atilim.edu.tr', 'Library Services', 'Staff_Member'),
   ('burak.arslan', 'placeholder', 'user', 'Burak', 'Arslan', 'burak.arslan@atilim.edu.tr', 'Architecture', 'Faculty'),
   ('selin.celik', 'placeholder', 'user', 'Selin', 'Celik', 'selin.celik@student.atilim.edu.tr', 'Industrial Engineering', 'Student'),
   ('emre.koc', 'placeholder', 'user', 'Emre', 'Koc', 'emre.koc@student.atilim.edu.tr', 'Computer Engineering', 'Student');

insert into staff (building_id, first_name, last_name, role, phone_number, shift) values
   (1, 'Hasan', 'Aydin', 'Cleaning', '+90-532-555-0101', 'Morning'),
   (2, 'Fatma', 'Ozkan', 'Cleaning', '+90-532-555-0102', 'Evening'),
   (3, 'Ali', 'Yildiz', 'Cleaning', '+90-532-555-0103', 'Morning'),
   (1, 'Murat', 'Polat', 'Maintenance', '+90-532-555-0104', 'Morning'),
   (4, 'Kemal', 'Erdem', 'Maintenance', '+90-532-555-0105', 'Evening'),
   (5, 'Osman', 'Kurt', 'Driver', '+90-532-555-0106', 'Morning'),
   (5, 'Huseyin', 'Tas', 'Driver', '+90-532-555-0107', 'Evening'),
   (5, 'Serkan', 'Acar', 'Driver', '+90-532-555-0108', 'Morning'),
   (3, 'Deniz', 'Kilic', 'Maintenance', '+90-532-555-0109', 'Night');

insert into room_facility (building_id, facility_name_or_code, facility_type, capacity) values
   (1, 'Classroom E-201', 'Classroom', 60),
   (1, 'Eng Restroom 1st Floor', 'Restroom', 6),
   (2, 'Arch Restroom 2nd Floor', 'Restroom', 6),
   (2, 'Studio A-104', 'Classroom', 40),
   (3, 'Study Room A-12', 'Study_Room', 4),
   (3, 'Study Room B-03', 'Study_Room', 6),
   (4, 'Pool Lane 1', 'Pool_Lane', 2),
   (4, 'Fitness Hall', 'Gym_Area', 30);

insert into service_call (facility_id, reported_by_user_id, assigned_staff_id, issue_type, description, status, created_at, resolved_at) values
   (3, 2, 4, 'Plumbing', 'The tap is leaking', 'Resolved', '2026-11-02 09:15', '2026-11-02 13:40'),
   (4, 6, 4, 'Electrical', 'The projector socket does not work', 'In Progress', '2026-11-10 10:05', null),
   (2, 1, 1, 'Cleaning', 'Restroom needs cleaning, paper towels are empty', 'Resolved', '2026-11-11 08:30', '2026-11-11 09:10'),
   (5, 4, null, 'Hardware', 'Desk lamp is broken', 'Pending', '2026-11-14 16:20', null),
   (7, 7, 5, 'Plumbing', 'Shower next to Pool Lane 1 is leaking', 'Resolved', '2026-11-05 07:50', '2026-11-06 11:00'),
   (8, 8, 5, 'Hardware', 'Treadmill 3 belt is torn', 'In Progress', '2026-11-15 18:10', null),
   (6, 3, 3, 'Cleaning', 'Coffee spilled on the carpet', 'Resolved', '2026-11-12 14:00', '2026-11-12 14:45'),
   (1, 5, null, 'Electrical', 'Two ceiling lights are flickering', 'Pending', '2026-11-16 09:30', null),
   (2, 8, 1, 'Cleaning', 'Soap dispensers are empty', 'Resolved', '2026-11-17 08:10', '2026-11-17 08:40'),
   (1, 3, null, 'Hardware', 'Whiteboard is coming loose from the wall', 'Pending', '2026-11-17 13:20', null),
   (5, 1, 9, 'Electrical', 'Power socket under the desk is dead', 'Resolved', '2026-11-13 10:00', '2026-11-13 15:30');

insert into facility_reservation (user_id, facility_id, start_time, end_time, attendee_count, status) values
   (1, 5, '2026-11-18 10:00', '2026-11-18 12:00', 3, 'Active'),
   (4, 5, '2026-11-18 12:00', '2026-11-18 14:00', 2, 'Active'),
   (7, 7, '2026-11-18 08:00', '2026-11-18 09:00', 1, 'Active'),
   (8, 8, '2026-11-18 18:00', '2026-11-18 19:30', 1, 'Active'),
   (2, 6, '2026-11-17 14:00', '2026-11-17 16:00', 5, 'Completed'),
   (1, 7, '2026-11-15 08:00', '2026-11-15 09:00', 1, 'Completed'),
   (3, 4, '2026-11-19 13:00', '2026-11-19 16:00', 25, 'Active'),
   (4, 5, '2026-11-18 11:00', '2026-11-18 13:00', 2, 'Cancelled');

insert into parking_spot_reservation (user_id, parking_area_name, spot_number, license_plate, reservation_date, status) values
   (3, 'Engineering Open Lot', 'A-04', '06ABC123', '2026-11-18', 'Active'),
   (6, 'Architecture Open Lot', 'B-15', '06DEF456', '2026-11-18', 'Active'),
   (4, 'Library Underground Lot', 'C-02', '34GHK789', '2026-11-18', 'Active'),
   (5, 'Engineering Open Lot', 'A-04', '06LMN321', '2026-11-17', 'Completed'),
   (3, 'Engineering Open Lot', 'A-05', '06ABC123', '2026-11-17', 'Completed'),
   (8, 'Architecture Open Lot', 'B-15', '06PRS654', '2026-11-19', 'Cancelled');

insert into shuttle_trip (driver_staff_id, route_name, departure_time, capacity) values
   (6, 'Metro - Campus Express', '2026-11-18 08:00', 30),
   (7, 'Metro - Campus Express', '2026-11-18 17:30', 30),
   (8, 'South Campus Ring', '2026-11-17 09:00', 15),
   (6, 'South Campus Ring', '2026-11-18 12:00', 15),
   (8, 'Metro - Campus Express', '2026-11-19 08:00', 30);

insert into shuttle_booking (trip_id, user_id, queue_number, status) values
   (1, 1, 1, 'Confirmed'),
   (1, 4, 2, 'Confirmed'),
   (1, 7, 3, 'Cancelled'),
   (1, 8, 4, 'Confirmed'),
   (2, 1, 1, 'Confirmed'),
   (3, 2, 1, 'Boarded'),
   (3, 6, 2, 'Boarded'),
   (4, 7, 1, 'Confirmed');
